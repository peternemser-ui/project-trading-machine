// Freedonia (AUTO TRADE) native shell.
//
// Windowing and process supervision only, per AUTO_TRADE_SPEC section 17.3: the shell spawns
// the existing Python backend on a free loopback port with a token it generates, waits until
// the service answers, then points its WebView2 window at it. No trading logic lives here,
// and the access model is unchanged — loopback-only plus a per-process secret, now held by
// the supervising process instead of printed to a terminal.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::TcpListener;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent};

struct Backend(Mutex<Option<Child>>);

fn free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .expect("bind an ephemeral loopback port")
        .local_addr()
        .expect("read local addr")
        .port()
}

/// Locate the repository root (the directory holding tools/dashboard.py).
///
/// Checked in order: TM_PROJECT_ROOT, the working directory and its parent (covers
/// `cargo run` from src-tauri/), then ancestors of the executable (covers a copied exe
/// left inside target/).
fn project_root() -> Option<PathBuf> {
    let has_backend = |p: &PathBuf| p.join("tools").join("dashboard.py").is_file();

    if let Ok(v) = std::env::var("TM_PROJECT_ROOT") {
        let p = PathBuf::from(v);
        if has_backend(&p) {
            return Some(p);
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        if has_backend(&cwd) {
            return Some(cwd);
        }
        if let Some(parent) = cwd.parent() {
            let p = parent.to_path_buf();
            if has_backend(&p) {
                return Some(p);
            }
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut dir = exe.parent().map(|p| p.to_path_buf());
        for _ in 0..6 {
            match dir {
                Some(d) => {
                    if has_backend(&d) {
                        return Some(d);
                    }
                    dir = d.parent().map(|p| p.to_path_buf());
                }
                None => break,
            }
        }
    }
    None
}

fn spawn_backend(root: &PathBuf, port: u16, token: &str) -> std::io::Result<Child> {
    let python = std::env::var("TM_PYTHON").unwrap_or_else(|_| "python".into());
    let mut cmd = Command::new(python);
    cmd.arg("tools/dashboard.py")
        .arg("--no-open")
        .arg("--port")
        .arg(port.to_string())
        .current_dir(root)
        .env("TM_SESSION_TOKEN", token)
        // Lets the backend exit on its own if this shell dies without running its exit
        // handler (Task Manager "End task", power loss of the process, a crash).
        .env("TM_SHELL_PID", std::process::id().to_string())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn()
}

/// Set the splash status line. The splash is our own static page, so eval is safe here;
/// nothing from the backend or ledger is interpolated.
fn set_status(win: &tauri::WebviewWindow, msg: &str, error: bool) {
    let msg = msg.replace('\\', "\\\\").replace('\'', "\\'");
    let js = format!(
        "var s=document.getElementById('status'); if(s){{s.textContent='{}'; s.className='{}';}}",
        msg,
        if error { "error" } else { "" }
    );
    let _ = win.eval(&js);
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .manage(Backend(Mutex::new(None)))
        .setup(|app| {
            let win = app
                .get_webview_window("main")
                .expect("main window from tauri.conf.json");

            let Some(root) = project_root() else {
                set_status(
                    &win,
                    "Could not find the repository (tools/dashboard.py). Set TM_PROJECT_ROOT \
                     or launch from the project directory.",
                    true,
                );
                return Ok(());
            };

            let port = free_port();
            let token = uuid::Uuid::new_v4().simple().to_string()
                + &uuid::Uuid::new_v4().simple().to_string();

            match spawn_backend(&root, port, &token) {
                Ok(child) => {
                    *app.state::<Backend>().0.lock().unwrap() = Some(child);
                }
                Err(e) => {
                    set_status(
                        &win,
                        &format!(
                            "Could not start Python ({e}). Is Python on PATH? \
                             Set TM_PYTHON to the interpreter if needed."
                        ),
                        true,
                    );
                    return Ok(());
                }
            }

            // Poll until the backend authenticates us, then navigate the window to it.
            let handle = win.clone();
            std::thread::spawn(move || {
                let url = format!("http://127.0.0.1:{port}/?t={token}");
                let probe = format!("http://127.0.0.1:{port}/api/run?t={token}");
                let deadline = Instant::now() + Duration::from_secs(90);
                loop {
                    match ureq::get(&probe).timeout(Duration::from_secs(2)).call() {
                        Ok(resp) if resp.status() == 200 => {
                            let _ = handle
                                .eval(&format!("window.location.replace('{}')", url));
                            return;
                        }
                        _ => {}
                    }
                    if Instant::now() > deadline {
                        set_status(
                            &handle,
                            "The backend did not become ready within 90 seconds. Check that \
                             `python tools/dashboard.py` runs from a terminal, then restart \
                             this app.",
                            true,
                        );
                        return;
                    }
                    set_status(&handle, "Starting local services\u{2026}", false);
                    std::thread::sleep(Duration::from_millis(400));
                }
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("build the Freedonia shell")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                // The backend dies with the shell: no orphaned loopback service holding
                // ledger data after the window closes. The Store/alias python.exe is a shim
                // that spawns the real interpreter as a grandchild, so a plain kill() of the
                // direct child orphans the actual server — kill the whole tree.
                if let Some(mut child) = app.state::<Backend>().0.lock().unwrap().take() {
                    #[cfg(windows)]
                    {
                        use std::os::windows::process::CommandExt;
                        let _ = Command::new("taskkill")
                            .args(["/PID", &child.id().to_string(), "/T", "/F"])
                            .creation_flags(0x0800_0000)
                            .status();
                    }
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        });
}


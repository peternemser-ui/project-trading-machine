"""Trading System Design Center backend.

User-authored strategies are parameterized variants of the registered sleeve engines, stored as
versioned documents under ``candidates/<id>/``. They run through the exact same pipeline,
checkers and simulator as the built-in playbooks — a draft is executable logic from the moment
it is created, never a mockup.
"""

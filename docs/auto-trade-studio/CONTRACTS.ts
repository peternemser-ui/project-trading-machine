/** Reference boundary models. Adapt to the audited repo and add runtime validators.
 * These types do not implement authorization, financial arithmetic, or execution.
 * Do not treat successful TypeScript compilation as a safety test.
 */
export type Id = string;
export type ISO8601 = string;
export type DecimalString = string & { readonly __decimal: unique symbol };
export type VersionHash = string & { readonly __versionHash: unique symbol };
export type Environment = 'DEMO' | 'REPLAY' | 'PAPER' | 'LIVE';
export type PermissionMode = 'LOCKED' | 'ENTRIES_ENABLED' | 'EXIT_ONLY' | 'RECONCILING';
export type DataQuality = 'FRESH' | 'DELAYED' | 'STALE' | 'MISSING' | 'GAP_DETECTED';
export type TruthState = 'READY' | 'WARMING_UP' | 'BLOCKED' | 'MISSING' | 'STALE';
export type ProtectionStatus = 'VERIFIED' | 'PARTIAL' | 'REJECTED' | 'UNVERIFIED' | 'NOT_APPLICABLE';
export type Owner = 'AI_MANAGED' | 'STRATEGY_MANAGED' | 'MANUAL';
export type Workspace = 'COMMAND_CENTER' | 'TRADING_DESK' | 'STRATEGY_STUDIO' | 'STRATEGY_LAB';

export type Scope =
  | { readonly environment: 'DEMO'; readonly fixtureId: Id }
  | { readonly environment: 'REPLAY'; readonly replaySessionId: Id; readonly runId: Id; readonly datasetVersion: VersionHash }
  | { readonly environment: 'PAPER' | 'LIVE'; readonly accountId: Id; readonly executionSessionId: Id };
export type BrokerScope = Extract<Scope, { environment: 'PAPER' | 'LIVE' }>;
export type ResearchScope = Exclude<Scope, BrokerScope>;

export interface InstrumentIdentity {
  readonly instrumentId: Id;
  readonly contractId: Id | null;
  readonly displaySymbol: string;
  readonly venue: string;
  readonly currency: string;
  readonly tickSize: DecimalString;
  readonly pointValue: DecimalString | null;
  readonly contractExpiry: string | null;
  readonly resolvedForTrading: boolean;
}
export interface DataProvenance {
  readonly sourceId: Id;
  readonly datasetVersion: VersionHash;
  readonly adjustment: 'RAW' | 'BACK_ADJUSTED' | 'OTHER_DOCUMENTED';
  readonly calendarVersion: VersionHash;
  readonly displayTimezone: string;
  readonly quality: DataQuality;
  readonly lastConfirmedAt: ISO8601 | null;
  readonly availabilityBasis: 'MEASURED' | 'DECLARED_ASSUMPTION' | 'SYNTHETIC';
}
export interface Bar {
  readonly instrumentId: Id;
  readonly contractId: Id | null;
  readonly intervalSeconds: number;
  readonly openTime: ISO8601;
  readonly closeTime: ISO8601;
  readonly availableAt: ISO8601;
  readonly receivedAt: ISO8601 | null;
  readonly complete: boolean;
  readonly open: DecimalString;
  readonly high: DecimalString;
  readonly low: DecimalString;
  readonly close: DecimalString;
  readonly volume: DecimalString | null;
  readonly sessionId: Id;
  readonly provenance: DataProvenance;
}
export interface Selection {
  readonly kind: 'PRESENTATION_SELECTION'; // Never an execution intent.
  readonly scope: Scope;
  readonly originWindowId: Id;
  readonly linkGroupId: Id;
  readonly eventId: Id;
  readonly instrumentId?: Id;
  readonly strategyVersion?: VersionHash;
  readonly runId?: Id;
  readonly cursorAt?: ISO8601;
  readonly range?: { readonly from: ISO8601; readonly to: ISO8601 };
  readonly selectedTradeId?: Id;
}
export interface ChartPanelConfig {
  readonly panelId: Id;
  readonly scope: Scope;
  readonly instrument: InstrumentIdentity;
  readonly chartStyle: 'CANDLE' | 'LINE';
  readonly intervalSeconds: number;
  readonly symbolLinkGroup: Id | null;
  readonly timeLinkGroup: Id | null;
  readonly cursorLinkGroup: Id | null;
  readonly followLatest: boolean;
  readonly visibleStudyIds: readonly Id[]; // Visibility never edits strategy logic.
}
export interface FeatureDefinition {
  readonly id: Id;
  readonly kind: 'EMA' | 'DONCHIAN' | 'ATR' | 'MACD' | 'ADX' | 'VWAP' | 'RVOL_TIME' | 'RSI' | 'BOLLINGER' | 'CUSTOM';
  readonly version: VersionHash;
  readonly intervalSeconds: number;
  readonly parameters: Readonly<Record<string, string | number | boolean>>;
  readonly inputField: string;
  readonly seedMethod: string;
  readonly warmupPolicy: string;
  readonly sessionAnchor: string | null;
  readonly missingDataPolicy: string;
  readonly inputVersion: VersionHash;
}
export type FeatureValue =
  | { readonly state: 'READY'; readonly values: Readonly<Record<string, DecimalString>>; readonly sourceBarClose: ISO8601; readonly availableAt: ISO8601 }
  | { readonly state: Exclude<TruthState, 'READY'>; readonly values: null; readonly reason: string; readonly availableAt: ISO8601 | null };

export type PortType = 'BARS' | 'PRICE' | 'VOLUME' | 'RATIO' | 'BOOLEAN' | 'QUANTITY' | 'SIGNAL_INTENT' | 'POLICY_REFERENCE';
export interface Port {
  readonly id: Id;
  readonly type: PortType;
  readonly direction: 'INPUT' | 'OUTPUT';
  readonly units: string;
  readonly intervalSeconds: number | null;
  readonly instrumentBinding: Id | 'INHERIT';
  readonly requiresCompletedBars: boolean;
}
export interface StrategyNode {
  readonly id: Id;
  readonly kind: string;
  readonly version: VersionHash;
  readonly ports: readonly Port[];
  readonly configuration: Readonly<Record<string, unknown>>;
  readonly opaqueCodeArtifact: Id | null;
}
export interface StrategyIR {
  readonly schemaVersion: string;
  readonly strategyId: Id;
  readonly versionHash: VersionHash;
  readonly state: 'DRAFT' | 'VALIDATING' | 'REVIEW_READY' | 'APPROVED' | 'RETIRED';
  readonly nodes: readonly StrategyNode[];
  readonly edges: readonly { readonly sourceNode: Id; readonly sourcePort: Id; readonly targetNode: Id; readonly targetPort: Id }[];
  readonly universePolicyId: Id;
  readonly sessionPolicyId: Id;
  readonly sizingPolicyId: Id;
  readonly exitProtectionPolicyId: Id;
  readonly tuningEnvelopeId: Id;
  readonly provenanceIds: readonly Id[];
}
export interface GraphValidationIssue {
  readonly severity: 'ERROR' | 'WARNING';
  readonly nodeId?: Id;
  readonly portId?: Id;
  readonly code: string;
  readonly message: string;
}
export interface ReadinessGate {
  readonly id: Id;
  readonly state: 'CONFIGURED' | 'UNCONFIGURED' | 'FAILED' | 'UNVERIFIED';
  readonly description: string;
  readonly actualValue: string | null;
  readonly proposedValue: string | null; // Never silently copied into actualValue.
  readonly verifiedAt: ISO8601 | null;
}
export interface CapitalPoolSnapshot {
  readonly revision: number;
  readonly scope: BrokerScope;
  readonly accountingPolicyId: Id;
  readonly equityReference: DecimalString;
  readonly equityReferenceAt: ISO8601;
  readonly currency: string;
  readonly allocationMeasure: string;
  readonly combinedCapFraction: DecimalString;
  readonly strategyCapFractionOfPool: DecimalString;
  readonly authorizedPool: DecimalString;
  readonly lossImpairment: DecimalString;
  readonly committed: DecimalString;
  readonly reservedForPendingEntries: DecimalString;
  readonly remainingCapacity: DecimalString;
  readonly ledgerVersion: VersionHash;
  readonly readiness: readonly ReadinessGate[];
}
export interface ProtectionEvidence {
  readonly positionId: Id;
  readonly orderIds: readonly Id[];
  readonly status: ProtectionStatus;
  readonly positionQuantity: DecimalString;
  readonly confirmedCoveredQuantity: DecimalString;
  readonly triggerPrice: DecimalString | null;
  readonly trail: { readonly kind: 'ABSOLUTE' | 'PERCENT'; readonly value: DecimalString } | null;
  readonly managedAt: 'EXCHANGE' | 'IBKR' | 'LOCAL_PC' | 'UNKNOWN';
  readonly capabilityEvidenceId: Id | null;
  readonly lastConfirmedAt: ISO8601 | null;
  readonly reason: string | null;
}
export interface ApprovalEnvelope {
  readonly approvalId: Id;
  readonly strategyVersion: VersionHash;
  readonly evidencePackageHash: VersionHash;
  readonly riskPolicyVersion: VersionHash;
  readonly tuningPolicyVersion: VersionHash;
  readonly scope: BrokerScope;
  readonly approvedBy: Id;
  readonly approvedAt: ISO8601;
  readonly expiresAt: ISO8601 | null;
}
export interface CommandBase {
  readonly commandId: Id;
  readonly idempotencyKey: string;
  readonly actorId: Id;
  readonly createdAt: ISO8601;
  readonly expectedRevision: number;
}
export type ReplayCommand = CommandBase & {
  readonly scope: ResearchScope;
  readonly kind: 'REPLAY_PLAY' | 'REPLAY_PAUSE' | 'REPLAY_STEP' | 'REPLAY_SEEK';
  readonly seekTo?: ISO8601;
};
export type OperationalCommand = CommandBase & {
  readonly scope: BrokerScope;
  readonly kind: 'PAUSE_NEW_ENTRIES' | 'CANCEL_ENTRY_ORDERS' | 'REDUCE_POSITION' | 'FLATTEN_AUTHORIZED_SCOPE' | 'APPLY_APPROVED_TUNING' | 'APPLY_APPROVED_ALLOCATION';
  readonly payload: Readonly<Record<string, unknown>>;
  readonly approvalId: Id | null;
};
export type CommandResult =
  | { readonly commandId: Id; readonly state: 'PENDING'; readonly acceptedAt: ISO8601 }
  | { readonly commandId: Id; readonly state: 'APPLIED'; readonly confirmedAt: ISO8601; readonly revision: number; readonly auditEventId: Id }
  | { readonly commandId: Id; readonly state: 'REJECTED' | 'RECONCILIATION_REQUIRED'; readonly reasons: readonly string[]; readonly revision: number };
export interface EventEnvelope<T> {
  readonly eventId: Id;
  readonly streamId: Id;
  readonly sequence: number;
  readonly scope: Scope;
  readonly eventAt: ISO8601;
  readonly receivedAt: ISO8601;
  readonly payload: T;
}
export interface ExperimentEvidence {
  readonly runId: Id;
  readonly strategyVersion: VersionHash;
  readonly datasetVersion: VersionHash;
  readonly riskPolicyVersion: VersionHash;
  readonly featureVersions: readonly VersionHash[];
  readonly window: { readonly from: ISO8601; readonly to: ISO8601 };
  readonly fiveYearCoverage: 'COMPLETE' | 'INCOMPLETE' | 'UNVERIFIED';
  readonly synthetic: boolean;
  readonly attemptedVariantCount: number;
  readonly costsAndFillsModel: string;
  readonly independenceLimitations: readonly string[];
  readonly issues: readonly string[];
}

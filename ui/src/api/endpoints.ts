import { api, keyPath } from "./client";
import { crawlReportOf, curationReportOf, isJob, syncReportOf } from "./jobs";
import type {
  ConnectedApp,
  NewToken,
  TokenCreate,
  TokenPolicy,
  TokensOut,
  EvalModel,
  SecretPolicy,
  ConnectInfo,
  AgentInstructionsInfo,
  AssetDetail,
  AssetPage,
  ChangeDecision,
  ChangesOut,
  ConnectionCreate,
  ConnectionKind,
  GitTestOut,
  GitTestRequest,
  DeploymentInfo,
  LimitRow,
  LimitValue,
  ConnectionOut,
  ConnectionPatch,
  ConnectionSaved,
  ConnectionTestOut,
  ConnectionTestRequest,
  CrawlOut,
  JobOut,
  EvalCompare,
  EvalGate,
  EvalRun,
  EvalRunDetail,
  EvalSuite,
  EvalSuiteDetail,
  CreateItemRequest,
  CurateRunOut,
  DiffOut,
  ItemDetail,
  ItemPage,
  LlmConnection,
  LlmConnectionCreate,
  LlmConnectionPatch,
  LlmConnections,
  LlmTestOut,
  InviteIn,
  InviteOut,
  Member,
  MemberPatch,
  MembersOut,
  SignInPolicy,
  LlmTestRequest,
  Me,
  Analytics,
  GoldenUsageDetail,
  GoldenUsageList,
  ObservabilitySummary,
  PackOut,
  PreviewOut,
  ProposalOut,
  ProposalResult,
  ReleaseOut,
  ReleasePage,
  SearchHit,
  SessionDetail,
  SessionPage,
  SessionRow,
  TurnPage,
  SourceCreate,
  SourceKindOut,
  SourceOut,
  SourceRemovedOut,
  WebhookRemovedOut,
  WebhookSecretOut,
  SyncReportOut,
  SuggestionDetail,
  SuggestionList,
  SuggestionSummary,
  VersionOut,
} from "./types";

export interface ItemFilters {
  type?: string;
  state?: string;
  scope?: string;
  managed_by?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export const endpoints = {
  me: () => api.get<Me>("/v1/me"),
  connect: () => api.get<ConnectInfo>("/v1/connect"),

  listItems: (f: ItemFilters) => api.get<ItemPage>("/v1/items", { limit: 200, ...f }),
  agentInstructions: () => api.get<AgentInstructionsInfo>("/v1/agent-instructions"),
  getItem: (key: string) => api.get<ItemDetail>(`/v1/items/${keyPath(key)}`),
  getVersion: (key: string, seq: number) =>
    api.get<VersionOut>(`/v1/items/${keyPath(key)}/versions/${seq}`),
  diffItem: (key: string, from?: number, to?: number) =>
    api.get<DiffOut>(`/v1/items/${keyPath(key)}/diff`, { from, to }),
  createItem: (req: CreateItemRequest) => api.post<ItemDetail>("/v1/items", req),
  updateItem: (key: string, body: string, meta: Record<string, unknown>) =>
    api.put<ItemDetail>(`/v1/items/${keyPath(key)}`, { body, meta }),
  deprecateItem: (key: string) => api.post<ItemDetail>(`/v1/items/${keyPath(key)}/deprecate`),
  updateOverlay: (key: string, overlay: Record<string, unknown>) =>
    api.put<ItemDetail>(`/v1/items/${keyPath(key)}/overlay`, { overlay }),

  listLlmConnections: () => api.get<LlmConnections>("/v1/llm-connections"),
  createLlmConnection: (req: LlmConnectionCreate) => api.post<LlmConnection>("/v1/llm-connections", req),
  updateLlmConnection: (id: string, req: LlmConnectionPatch) => api.patch<LlmConnection>(`/v1/llm-connections/${id}`, req),
  deleteLlmConnection: (id: string) => api.del(`/v1/llm-connections/${id}`),
  testLlmConnection: (req: LlmTestRequest) => api.post<LlmTestOut>("/v1/llm-connections/test", req),

  listMembers: () => api.get<MembersOut>("/v1/members"),
  inviteMembers: (req: InviteIn) => api.post<InviteOut>("/v1/members", req),
  updateMember: (id: string, req: MemberPatch) => api.patch<Member>(`/v1/members/${id}`, req),
  cancelInvite: (id: string) => api.del(`/v1/members/${id}`),
  setSignIn: (req: SignInPolicy) => api.put<SignInPolicy>("/v1/members/sign-in", req),

  listTokens: (all: boolean) => api.get<TokensOut>(`/v1/tokens${all ? "?all=true" : ""}`),
  createToken: (req: TokenCreate) => api.post<NewToken>("/v1/tokens", req),
  rotateToken: (id: string, graceHours: number) => api.post<NewToken>(`/v1/tokens/${id}/rotate`, { grace_hours: graceHours }),
  revokeToken: (id: string) => api.del(`/v1/tokens/${id}`),
  setTokenPolicy: (maxDays: number) => api.put<TokenPolicy>("/v1/tokens/policy", { max_days: maxDays }),
  listApps: (all: boolean) => api.get<ConnectedApp[]>(`/v1/tokens/apps${all ? "?all=true" : ""}`),
  revokeApp: (id: string) => api.del(`/v1/tokens/apps/${id}`),

  listSources: () => api.get<SourceOut[]>("/v1/sources"),
  listSourceKinds: () => api.get<SourceKindOut[]>("/v1/source-kinds"),
  /** Queues the sync (202) and waits for the job; resolves with its report. */
  syncSource: async (id: string): Promise<SyncReportOut> => {
    const r = await api.post<SyncReportOut | JobOut>(`/v1/sources/${id}/sync`);
    return isJob(r) ? syncReportOf(r) : r;
  },
  syncSourceWithFiles: (id: string, form: FormData) => api.upload<SyncReportOut>(`/v1/sources/${id}/sync`, form),
  createSource: (req: SourceCreate) => api.post<SourceOut>("/v1/sources", req),
  updateSource: (id: string, config: Record<string, unknown>) => api.put<SourceOut>(`/v1/sources/${id}`, { config }),
  deleteSource: (id: string) => api.del<SourceRemovedOut>(`/v1/sources/${id}`),
  setSourceWebhook: (id: string) => api.post<WebhookSecretOut>(`/v1/sources/${id}/webhook`),
  removeSourceWebhook: (id: string) => api.del<WebhookRemovedOut>(`/v1/sources/${id}/webhook`),

  testGit: (req: GitTestRequest) => api.post<GitTestOut>("/v1/sources/git/test", req),
  listConnectionKinds: () => api.get<ConnectionKind[]>("/v1/connection-kinds"),
  secretPolicy: () => api.get<SecretPolicy>("/v1/secret-policy"),
  getLimits: () => api.get<LimitRow[]>("/v1/settings/limits"),
  putLimits: (values: Record<string, LimitValue>) => api.put<LimitRow[]>("/v1/settings/limits", { values }),
  getDeployment: () => api.get<DeploymentInfo>("/v1/settings/deployment"),
  createConnection: (req: ConnectionCreate) => api.post<ConnectionSaved>("/v1/connections", req),
  updateConnection: (id: string, req: ConnectionPatch) => api.patch<ConnectionSaved>(`/v1/connections/${id}`, req),
  deleteConnection: (id: string) => api.del(`/v1/connections/${id}`),
  testConnection: (req: ConnectionTestRequest) => api.post<ConnectionTestOut>("/v1/connections/test", req),
  /** Queues the crawl (202) and waits for the job; resolves with its report. */
  crawlConnection: async (id: string): Promise<CrawlOut> => {
    const r = await api.post<CrawlOut | JobOut>(`/v1/connections/${id}/crawl`);
    return isJob(r) ? crawlReportOf(r) : r;
  },

  listProposals: () => api.get<{ proposals: ProposalOut[] }>("/v1/proposals"),
  acceptProposal: (key: string, req: { key?: string; body?: string; meta?: Record<string, unknown> }) =>
    api.post<ProposalResult>(`/v1/proposals/${keyPath(key)}/accept`, req),
  rejectProposal: (key: string, reason: string) =>
    api.post<ProposalResult>(`/v1/proposals/${keyPath(key)}/reject`, { reason }),

  listSuggestions: (q: { status?: string; sort?: string; source?: string; limit?: number; offset?: number }) =>
    api.get<SuggestionList>("/v1/suggestions", { limit: 100, ...q }),
  /** Every suggestion matching the filter, fetched in pages of 200 (the server's maximum). */
  listAllSuggestions: async (q: { status?: string; sort?: string; source?: string }): Promise<SuggestionList> => {
    const first = await api.get<SuggestionList>("/v1/suggestions", { ...q, limit: 200, offset: 0 });
    const suggestions = [...first.suggestions];
    while (suggestions.length < first.total) {
      const page = await api.get<SuggestionList>("/v1/suggestions", { ...q, limit: 200, offset: suggestions.length });
      if (page.suggestions.length === 0) break;
      suggestions.push(...page.suggestions);
    }
    return { ...first, suggestions };
  },
  getSuggestion: (id: string) => api.get<SuggestionDetail>(`/v1/suggestions/${id}`),
  acceptSuggestionChange: (
    id: string,
    changeId: string,
    req: { body?: string; meta?: Record<string, unknown>; key?: string; add_eval_case?: boolean },
  ) => api.post<ChangeDecision>(`/v1/suggestions/${id}/changes/${changeId}/accept`, req),
  rejectSuggestionChange: (id: string, changeId: string, reason: string | null) =>
    api.post<ChangeDecision>(`/v1/suggestions/${id}/changes/${changeId}/reject`, { reason }),
  dismissSuggestion: (id: string, reason: string) =>
    api.post<SuggestionSummary>(`/v1/suggestions/${id}/dismiss`, { reason }),
  completeSuggestion: (id: string) => api.post<SuggestionSummary>(`/v1/suggestions/${id}/complete`),
  /** Queues a curation pass (202) and waits for the job; resolves with its counts. */
  runCuration: async (useLlm: boolean): Promise<CurateRunOut> => {
    const r = await api.post<CurateRunOut | JobOut>("/v1/curate/run", { use_llm: useLlm });
    return isJob(r) ? curationReportOf(r) : r;
  },

  listJobs: (status?: JobOut["status"]) =>
    api.get<JobOut[]>(`/v1/jobs?limit=100${status ? `&status=${status}` : ""}`),
  /** One source's recent syncs (its source.sync jobs), newest first. */
  listSourceSyncs: (sourceId: string, limit = 20) =>
    api.get<JobOut[]>(`/v1/jobs?kind=source.sync&subject_id=${encodeURIComponent(sourceId)}&limit=${limit}`),
  retryJob: (id: number) => api.post<JobOut>(`/v1/jobs/${id}/retry`),

  listChanges: () => api.get<ChangesOut>("/v1/changes"),
  createPreview: (keys: string[] | null, note: string | null) =>
    api.post<PreviewOut>("/v1/previews", { keys, note }),
  getPreview: (id: string) => api.get<PreviewOut>(`/v1/previews/${id}`),
  publish: (id: string, overrideReason?: string) =>
    api.post<ReleaseOut>(`/v1/previews/${id}/publish`, overrideReason ? { override_reason: overrideReason } : {}),
  listReleases: (kind: "published" | "preview" = "published") =>
    api.get<ReleasePage>("/v1/releases", { kind, limit: 100 }),
  rollback: (id: string) => api.post<ReleaseOut>(`/v1/releases/${id}/rollback`),

  search: (query: string, k = 8) => api.post<SearchHit[]>("/v1/search", { query, k }),
  pack: (question: string) => api.post<PackOut>("/v1/context-pack", { question }),
  previewSearch: (id: string, query: string, k = 8) =>
    api.post<SearchHit[]>(`/v1/previews/${id}/search`, { query, k }),
  previewPack: (id: string, question: string) =>
    api.post<PackOut>(`/v1/previews/${id}/context-pack`, { question }),

  summary: (days: number) => api.get<ObservabilitySummary>("/v1/observability/summary", { days }),
  goldenUsage: (days: number) => api.get<GoldenUsageList>("/v1/golden-queries/usage", { days }),
  goldenUsageOf: (key: string, days: number) => api.get<GoldenUsageDetail>(`/v1/golden-queries/usage/${keyPath(key)}`, { days }),
  analytics: (days: number) => api.get<Analytics>("/v1/observability/analytics", { days }),
  listSessions: (q: { client?: string; status?: string; user_id?: string; limit?: number; offset?: number }) =>
    api.get<SessionPage>("/v1/sessions", { limit: 50, ...q }),
  listTurns: (q: { client?: string; status?: string; user_id?: string; limit?: number; offset?: number }) =>
    api.get<TurnPage>("/v1/turns", { limit: 50, ...q }),
  getSession: (id: string) => api.get<SessionDetail>(`/v1/sessions/${id}`),
  setSensitive: (id: string, sensitive: boolean) =>
    api.post<SessionRow>(`/v1/sessions/${id}/sensitive`, { sensitive }),

  listConnections: () => api.get<ConnectionOut[]>("/v1/connections"),
  listAssets: (q: { connection?: string; q?: string }) =>
    api.get<AssetPage>("/v1/assets", { limit: 500, ...q }),
  getAsset: (id: string) => api.get<AssetDetail>(`/v1/assets/${id}`),

  listEvalSuites: () => api.get<EvalSuite[]>("/v1/evals/suites"),
  evalModel: (suite: string, model?: string) => api.get<EvalModel>("/v1/evals/model", { suite, ...(model ? { model } : {}) }),
  getEvalSuite: (key: string) => api.get<EvalSuiteDetail>(`/v1/evals/suites/${keyPath(key)}`),
  saveEvalSuite: (yaml: string) => api.post<EvalSuite>("/v1/evals/suites", { yaml }),
  listEvalRuns: (q: { suite_key?: string; release_id?: string; limit?: number }) =>
    api.get<EvalRun[]>("/v1/evals/runs", { limit: 100, ...q }),
  getEvalRun: (id: string) => api.get<EvalRunDetail>(`/v1/evals/runs/${id}`),
  startEvalRun: (suiteKey: string, releaseId: string, model?: string) =>
    api.post<EvalRun>("/v1/evals/runs", { suite_key: suiteKey, release_id: releaseId, model: model || null }),
  compareEvalRuns: (a: string, b: string) => api.get<EvalCompare>("/v1/evals/compare", { a, b }),
  previewGate: (id: string) => api.get<EvalGate>(`/v1/previews/${id}/evals`),
  runPreviewEvals: (id: string) => api.post<EvalGate>(`/v1/previews/${id}/evals`, {}),
};

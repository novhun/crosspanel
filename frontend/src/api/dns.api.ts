import { apiClient } from "./client";
import type {
  DnsCloudRecord,
  DnsCloudRecordPayload,
  DnsFullAccountResponse,
  DnsLookupResponse,
  DnsOverviewResponse,
  DnsTokenDiagnostics,
  LocalDnsRecordItem,
  LocalDnsRecordPayload,
} from "@/types/dns.types";

export const dnsApi = {
  getOverview: () => apiClient.get<DnsOverviewResponse>("/dns/overview"),

  getCloudAccountFullDns: (connId: number, accountId = "") =>
    apiClient.get<DnsFullAccountResponse>(
      `/dns/cloud/${connId}/full${accountId ? `?account_id=${encodeURIComponent(accountId)}` : ""}`
    ),

  listCloudRecords: (connId: number, zoneId: string, recordType = "", search = "") => {
    const params = new URLSearchParams();
    if (recordType) params.set("record_type", recordType);
    if (search) params.set("search", search);
    const qs = params.toString();
    return apiClient.get<{
      connection_id: number;
      zone_id: string;
      provider: string;
      source_mode?: string;
      warning?: string;
      token_diagnostics?: DnsTokenDiagnostics | null;
      records: DnsCloudRecord[];
    }>(`/dns/cloud/${connId}/zones/${encodeURIComponent(zoneId)}/records${qs ? `?${qs}` : ""}`);
  },

  createCloudRecord: (connId: number, zoneId: string, payload: DnsCloudRecordPayload) =>
    apiClient.post<{ success: boolean; record: DnsCloudRecord }>(
      `/dns/cloud/${connId}/zones/${encodeURIComponent(zoneId)}/records`,
      payload
    ),

  updateCloudRecord: (connId: number, zoneId: string, recordId: string, payload: DnsCloudRecordPayload) =>
    apiClient.put<{ success: boolean; record: DnsCloudRecord }>(
      `/dns/cloud/${connId}/zones/${encodeURIComponent(zoneId)}/records/${encodeURIComponent(recordId)}`,
      payload
    ),

  deleteCloudRecord: (connId: number, zoneId: string, recordId: string) =>
    apiClient.delete<{ success: boolean; deleted_id: string }>(
      `/dns/cloud/${connId}/zones/${encodeURIComponent(zoneId)}/records/${encodeURIComponent(recordId)}`
    ),

  syncToCloud: (payload: {
    conn_id: number;
    zone_id: string;
    domain: string;
    record_type: string;
    content: string;
    ttl?: number;
    proxied?: boolean;
  }) =>
    apiClient.post<{ success: boolean; action: string; record: DnsCloudRecord }>("/dns/sync-to-cloud", payload),

  listLocalRecords: () =>
    apiClient.get<{
      records: LocalDnsRecordItem[];
      hosts_entries: DnsOverviewResponse["hosts_entries"];
      preview: string;
      apply_command: string;
      hosts_writable: boolean;
    }>("/dns/local/records"),

  createLocalRecord: (payload: LocalDnsRecordPayload) =>
    apiClient.post<{ success: boolean; record: LocalDnsRecordItem }>("/dns/local/records", payload),

  updateLocalRecord: (recordId: number, payload: LocalDnsRecordPayload) =>
    apiClient.put<{ success: boolean; record: LocalDnsRecordItem }>(`/dns/local/records/${recordId}`, payload),

  deleteLocalRecord: (recordId: number) =>
    apiClient.delete<{ success: boolean; deleted_id: number }>(`/dns/local/records/${recordId}`),

  syncLocalFromPanel: () =>
    apiClient.post<{
      success: boolean;
      added_count: number;
      records: LocalDnsRecordItem[];
    }>("/dns/local/sync-from-panel"),

  applyHosts: () =>
    apiClient.post<{
      success: boolean;
      applied_to_system: boolean;
      requires_sudo: boolean;
      message: string;
      preview: string;
      apply_command: string;
    }>("/dns/local/apply-hosts"),

  lookup: (domain: string, recordType = "A") =>
    apiClient.get<DnsLookupResponse>(
      `/dns/lookup?domain=${encodeURIComponent(domain)}&record_type=${encodeURIComponent(recordType)}`
    ),
};

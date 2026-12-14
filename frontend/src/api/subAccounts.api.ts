import { apiClient } from "./client";
import type { SubAccount, SubAccountResource } from "@/components/cp/sub-account-data";

export interface SubAccountsListResponse {
  accounts: SubAccount[];
  available_resources: SubAccountResource[];
  max_sub_accounts?: number;
  default_deployments?: number;
}

export type SubAccountPayload = Omit<SubAccount, "id"> & { password?: string };

export const subAccountsApi = {
  me: () =>
    apiClient.get<{
      account: SubAccount;
      allocated_resources: SubAccountResource[];
    }>("/sub-accounts/me"),
  list: () => apiClient.get<SubAccountsListResponse>("/sub-accounts"),
  create: (payload: SubAccountPayload) => apiClient.post<SubAccount>("/sub-accounts", payload),
  update: (id: number, payload: SubAccountPayload) => apiClient.put<SubAccount>(`/sub-accounts/${id}`, payload),
  toggle: (id: number) => apiClient.post<SubAccount>(`/sub-accounts/${id}/toggle`),
  remove: (id: number) => apiClient.delete<{ success: boolean; id: number }>(`/sub-accounts/${id}`),
};

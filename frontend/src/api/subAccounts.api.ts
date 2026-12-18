import { apiClient } from "./client";
import type { OsUserResult, SubAccount, SubAccountResource } from "@/components/cp/sub-account-data";

export type SubAccountWithResult = SubAccount & { osUserResult?: OsUserResult };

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
  create: (payload: SubAccountPayload) => apiClient.post<SubAccountWithResult>("/sub-accounts", payload),
  update: (id: number, payload: SubAccountPayload) => apiClient.put<SubAccountWithResult>(`/sub-accounts/${id}`, payload),
  toggle: (id: number) => apiClient.post<SubAccountWithResult>(`/sub-accounts/${id}/toggle`),
  createOsUser: (id: number, payload: { username?: string; terminal: boolean }) =>
    apiClient.post<SubAccountWithResult>(`/sub-accounts/${id}/os-user`, payload),
  remove: (id: number, opts: { deleteOsUser?: boolean; removeHome?: boolean } = {}) =>
    apiClient.delete<{ success: boolean; id: number; osUserResult?: OsUserResult }>(
      `/sub-accounts/${id}?delete_os_user=${opts.deleteOsUser !== false}&remove_home=${Boolean(opts.removeHome)}`,
    ),
};

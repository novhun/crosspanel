import { apiClient } from "./client";

export interface UserProfile {
  id: number;
  username: string;
  email: string;
  display_name: string;
  role: "Administrator" | "Operator" | "Developer" | "Viewer" | string;
  status: "active" | "disabled" | string;
  avatar?: string;
  two_factor_enabled: boolean;
  last_login?: string | null;
  created_at?: string;
}

export interface LoginResponse {
  success: boolean;
  requires_2fa?: boolean;
  temp_token?: string;
  username?: string;
  display_name?: string;
  message?: string;
  access_token?: string;
  token_type?: string;
  user?: UserProfile;
}

export interface TwoFactorSetupResponse {
  success: boolean;
  secret: string;
  secret_formatted: string;
  otpauth_url: string;
  qr_svg_data_uri: string;
  issuer: string;
  account: string;
  two_factor_enabled?: boolean;
  user?: UserProfile;
}

export interface ApiTokenItem {
  id: number;
  user_id: number;
  name: string;
  token_masked: string;
  prefix: string;
  created_at: string;
  last_used_at?: string | null;
  is_revoked: boolean;
}

export interface AuthSessionItem {
  id: number;
  user_id: number;
  ip_address: string;
  user_agent: string;
  created_at: string;
  last_active: string;
  is_active: boolean;
}

export interface GeneralSettings {
  panel_name: string;
  panel_port: string;
  target_os: string;
  detected_os?: string;
  host_os?: string;
  host_platform?: string;
  timezone: string;
  terminal_enabled: boolean;
  two_factor_auth: boolean;
  auto_updates: boolean;
  login_path: string;
  sub_account_default_deployments?: number;
  sub_account_max_limit?: number;
}

export const authApi = {
  // Authentication
  login: (payload: { username: string; password: string; otp_code?: string }) =>
    apiClient.post<LoginResponse>("/auth/login", payload),

  verifyLogin2FA: (payload: { temp_token: string; code: string }) =>
    apiClient.post<LoginResponse>("/auth/login/verify-2fa", payload),

  getMe: () =>
    apiClient.get<{ user: UserProfile; active_tokens_count: number; sessions: AuthSessionItem[] }>("/auth/me"),

  changePassword: (payload: { current_password: string; new_password: string; confirm_password?: string }) =>
    apiClient.post<{ success: boolean; message: string }>("/auth/change-password", payload),

  updateProfile: (payload: { display_name?: string; email?: string; avatar?: string }) =>
    apiClient.put<{ success: boolean; message: string; user: UserProfile }>("/auth/profile", payload),

  getTokens: () => apiClient.get<ApiTokenItem[]>("/auth/tokens"),

  createToken: (payload: { name: string }) =>
    apiClient.post<{ success: boolean; message: string; token: string; id: number; name: string }>(
      "/auth/tokens",
      payload
    ),

  revokeToken: (tokenId: number) =>
    apiClient.delete<{ success: boolean; message: string }>(`/auth/tokens/${tokenId}`),

  // Current user 2FA enrollment & management
  setup2FA: () => apiClient.post<TwoFactorSetupResponse>("/auth/2fa/setup"),

  verify2FA: (payload: { code: string }) =>
    apiClient.post<{ success: boolean; two_factor_enabled: boolean; user: UserProfile; message: string }>(
      "/auth/2fa/verify",
      payload
    ),

  disable2FA: (payload: { password?: string; code?: string }) =>
    apiClient.post<{ success: boolean; two_factor_enabled: boolean; user: UserProfile; message: string }>(
      "/auth/2fa/disable",
      payload
    ),

  toggle2FA: (payload: { enabled: boolean; code?: string }) =>
    apiClient.post<{ success: boolean; two_factor_enabled: boolean; message: string }>("/auth/2fa/toggle", payload),

  getSessions: () => apiClient.get<AuthSessionItem[]>("/auth/sessions"),

  // User Management
  listUsers: () => apiClient.get<UserProfile[]>("/users"),

  createUser: (payload: {
    username: string;
    email: string;
    password: string;
    display_name?: string;
    role?: string;
    status?: string;
  }) =>
    apiClient.post<{ success: boolean; message: string; user: UserProfile }>("/users", payload),

  getUser: (userId: number) => apiClient.get<UserProfile>(`/users/${userId}`),

  updateUser: (
    userId: number,
    payload: { display_name?: string; email?: string; role?: string; status?: string }
  ) =>
    apiClient.put<{ success: boolean; message: string; user: UserProfile }>(`/users/${userId}`, payload),

  resetUserPassword: (userId: number, payload: { new_password: string }) =>
    apiClient.post<{ success: boolean; message: string }>(`/users/${userId}/reset-password`, payload),

  deleteUser: (userId: number) =>
    apiClient.delete<{ success: boolean; message: string }>(`/users/${userId}`),

  // Admin 2FA management for team users
  setupUser2FA: (userId: number) =>
    apiClient.post<TwoFactorSetupResponse>(`/users/${userId}/2fa/setup`),

  verifyUser2FA: (userId: number, payload: { code: string }) =>
    apiClient.post<{ success: boolean; two_factor_enabled: boolean; user: UserProfile; message: string }>(
      `/users/${userId}/2fa/verify`,
      payload
    ),

  disableUser2FA: (userId: number) =>
    apiClient.post<{ success: boolean; two_factor_enabled: boolean; user: UserProfile; message: string }>(
      `/users/${userId}/2fa/disable`
    ),

  // System general settings
  getGeneralSettings: () => apiClient.get<GeneralSettings>("/system/settings"),

  saveGeneralSettings: (payload: Partial<GeneralSettings>) =>
    apiClient.post<{ success: boolean; message: string }>("/system/settings", payload),
};

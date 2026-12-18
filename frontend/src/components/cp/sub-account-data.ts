export const PRO_SUB_ACCOUNT_LIMIT = 100;
export const DEFAULT_SUB_ACCOUNT_DEPLOYMENTS = 2;
export function canAddSubAccount(count: number, maxLimit = PRO_SUB_ACCOUNT_LIMIT) { return count < maxLimit; }
export type SubAccountResourceType = "Website" | "Database" | "Deployment";
export type SubAccountResource = { name: string; type: SubAccountResourceType };
export type SubAccount = {
  id: number; name: string; email: string; enabled: boolean;
  disk: number; traffic: number; sites: number; databases: number; deployments: number;
  usedDisk: number; usedTraffic: number; usedDeployments?: number; resources: string[];
  osUser?: SubAccountOsUser | undefined;
  /** Create form only: also create a real server (OS) user account */
  createOsUser?: boolean | undefined;
  osUsername?: string | undefined;
  osTerminal?: boolean | undefined;
};
export type SubAccountOsUser = {
  username: string;
  status: "none" | "pending" | "created" | "failed";
  home: string;
  terminal: boolean;
  message: string;
};
export type OsUserResult = { success?: boolean; message?: string; command?: string; requires_terminal?: boolean };
export const initialSubAccounts: SubAccount[] = [
  { id: 1, name: "Website Team", email: "web@example.com", enabled: true, disk: 20, traffic: 100, sites: 5, databases: 3, deployments: 3, usedDisk: 6.4, usedTraffic: 24.8, usedDeployments: 0, resources: ["app.crosspanel.dev", "app_core"] },
  { id: 2, name: "Blog Editor", email: "blog@example.com", enabled: true, disk: 10, traffic: 50, sites: 2, databases: 2, deployments: 2, usedDisk: 3.2, usedTraffic: 12.5, usedDeployments: 0, resources: ["blog.crosspanel.dev", "wp_production"] },
  { id: 3, name: "Staging Team", email: "staging@example.com", enabled: false, disk: 15, traffic: 75, sites: 3, databases: 2, deployments: 2, usedDisk: 1.8, usedTraffic: 4.2, usedDeployments: 0, resources: ["staging.crosspanel.dev", "staging_db"] },
];
export const availableResources: SubAccountResource[] = [
  { name: "app.crosspanel.dev", type: "Website" }, { name: "blog.crosspanel.dev", type: "Website" }, { name: "staging.crosspanel.dev", type: "Website" },
  { name: "app_core", type: "Database" }, { name: "wp_production", type: "Database" }, { name: "staging_db", type: "Database" },
];
export function accountResources(account: SubAccount, catalog: SubAccountResource[] = availableResources) {
  return catalog.filter(resource => account.resources.includes(resource.name));
}
export function quotaError(account: SubAccount, catalog: SubAccountResource[] = availableResources) {
  if (account.disk < account.usedDisk || account.traffic < account.usedTraffic) return "Quota cannot be lower than sample usage.";
  const deploymentLimit = account.deployments ?? DEFAULT_SUB_ACCOUNT_DEPLOYMENTS;
  if (deploymentLimit < (account.usedDeployments ?? 0)) return "Deployment quota cannot be lower than active deployments.";
  const resources = accountResources(account, catalog);
  if (
    resources.filter(r => r.type === "Website").length > account.sites ||
    resources.filter(r => r.type === "Database").length > account.databases ||
    resources.filter(r => r.type === "Deployment").length > deploymentLimit
  ) {
    return "Allocated resources exceed the website, database, or deployment quota.";
  }
  return "";
}
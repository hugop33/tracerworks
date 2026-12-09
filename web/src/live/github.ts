/** A project's places on GitHub: its repository, an issue, its Actions — one spelling for every screen. */
export const repoUrl = (repo: string): string => `https://github.com/${repo}`;
export const issueUrl = (repo: string, n: number): string => `${repoUrl(repo)}/issues/${n}`;
export const actionsUrl = (repo: string): string => `${repoUrl(repo)}/actions`;

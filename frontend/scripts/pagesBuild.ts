import { PRERENDER_CADENCE_GIT_BRANCH } from '../src/constants/prerender.ts';

/** True on the production website build: Cloudflare Pages building the release branch. */
export function isReleaseBuild(env: NodeJS.ProcessEnv): boolean {
  return env.CF_PAGES === '1' && env.CF_PAGES_BRANCH === PRERENDER_CADENCE_GIT_BRANCH;
}

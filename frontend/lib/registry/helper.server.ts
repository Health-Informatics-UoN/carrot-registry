import "server-only";

import { getSession } from "@/auth/session";
import { sssomUploadsEnabled } from "@/constants";
import type {
  LifecycleResult,
  MappingSetDetail,
  MappingSetSeries,
} from "@/types/mapping-registry";
import { ApiError } from "../api/error";
import request from "../api/request";

/**
 * Registry helpers that need the session or call the API. Pure helpers that
 * client components may use live in ./helper.
 */

/**
 * Whether to offer the caller an upload of a new version of a set that was
 * uploaded from an SSSOM file. Sets published from another system (Mapper)
 * get new versions from there, so never from here.
 *
 * Only the set's owner may add versions; the upload check refuses anyone
 * else with `set_uri_not_owned`, registry admins and other versions'
 * publishers included, so they don't get the button.
 */
export async function canUploadVersion(
  series: MappingSetSeries,
): Promise<boolean> {
  if (!sssomUploadsEnabled()) return false;
  if (series.source_system) return false;
  if (!(await getSession())) return false;
  return series.can_add_version;
}

export async function changeVersionStatus(
  url: string,
  body: object | undefined,
  fallback: string,
): Promise<LifecycleResult> {
  try {
    const mappingSet = await request<MappingSetDetail>(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    return { ok: true, mappingSet };
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 401 || error.status === 403) {
        return {
          ok: false,
          message: "You don't have permission to change this mapping set.",
        };
      }
      if (error.status === 404) {
        return {
          ok: false,
          message: "This mapping set version was not found.",
        };
      }
      if (error.message !== "An error occurred") {
        return { ok: false, message: error.message };
      }
    }
    return { ok: false, message: fallback };
  }
}

import type { ReadonlyURLSearchParams } from "next/navigation";
import type { useRouter } from "next/navigation";

type Router = ReturnType<typeof useRouter>;

/** Sets (or, when empty, removes) one search param and navigates there. */
export function navigateWithSearchParam(
  paramName: string,
  param: string | number | string[],
  router: Router,
  searchParams: ReadonlyURLSearchParams,
) {
  const currentParams = new URLSearchParams(Array.from(searchParams.entries()));
  if (param) {
    currentParams.set(paramName, param.toString());
  } else {
    currentParams.delete(paramName);
  }
  router.push(`?${currentParams.toString()}`, { scroll: false });
}

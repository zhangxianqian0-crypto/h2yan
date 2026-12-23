export function cloudRoute() {
  const raw = new URLSearchParams(location.search).get("page") || "/login";
  return new URL(
    /^\/(reports|login)([/?#]|$)/.test(raw) ? raw : "/login",
    location.origin,
  );
}
export const address = (to: string) =>
  location.pathname + "?page=" + encodeURIComponent(to);
export const cloudReplace = (to: string) => location.replace(address(to));
export const cloudHistory = (to: string) =>
  history.replaceState(null, "", address(to));
export const usePathname = () => cloudRoute().pathname;
export function redirect(to: string) {
  cloudReplace(to);
}
export default function Image({ unoptimized, ...p }: any) {
  return <img {...p} />;
}

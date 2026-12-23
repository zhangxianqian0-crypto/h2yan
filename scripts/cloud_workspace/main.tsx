import "./app/assistant.css";
import "./app/globals.css";
import "./app/writing.css";
import "./app/library.css";
import "./app/team.css";
import "./app/workbench.css";
import { createRoot } from "react-dom/client";
import { address, cloudRoute } from "./nav";
import { Workspace } from "./components/workspace";
import Login from "./app/login/page";
import Reports from "./app/reports/page";
import Writer from "./components/writer";
import Book from "./components/book";
import Outline from "./components/outline";
const route = cloudRoute();
const match = route.pathname.match(
  /^\/reports\/([a-f0-9]{32})\/(write|preview|outline)$/,
);
const View =
  match?.[2] === "write" ? Writer : match?.[2] === "preview" ? Book : Outline;
function links() {
  for (const a of document.querySelectorAll(
    'a[href^="/reports"],a[href^="/login"]',
  )) {
    a.setAttribute("href", address(a.getAttribute("href")!));
  }
}
new MutationObserver(links).observe(document.body, {
  childList: true,
  subtree: true,
  attributes: true,
  attributeFilter: ["href"],
});
createRoot(document.getElementById("root")!).render(
  route.pathname === "/login" ? (
    <Login />
  ) : (
    <Workspace>{match ? <View id={match[1]} /> : <Reports />}</Workspace>
  ),
);

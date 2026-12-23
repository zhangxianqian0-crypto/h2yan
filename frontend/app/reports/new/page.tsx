import { redirect } from "next/navigation";

// Older bookmarks open the same saved draft in the workbench.
export default function NewReport() {
  redirect("/reports#project-input");
}

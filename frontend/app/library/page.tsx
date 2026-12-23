import { INTERNAL_TEXT } from "@/lib/internal";
import { redirect } from "next/navigation";
import { Workspace } from "@/components/workspace";
import { Library } from "@/components/library";
export default function Page() {
  if (INTERNAL_TEXT) redirect("/reports");
  return (
    <Workspace>
      <Library />
    </Workspace>
  );
}

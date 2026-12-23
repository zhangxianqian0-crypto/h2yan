import { INTERNAL_TEXT } from "@/lib/internal";
import { redirect } from "next/navigation";
import { cookies } from "next/headers";
export default async function Index() {
  redirect(
    (await cookies()).has(INTERNAL_TEXT ? "h2_internal_session" : "h2_session")
      ? "/reports"
      : "/login",
  );
}

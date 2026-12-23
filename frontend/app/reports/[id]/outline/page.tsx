import Outline from "@/components/outline";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <Outline id={id} />;
}

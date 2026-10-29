import Portal from "../../portal";
export const dynamic = "force-dynamic";
export default async function Page({
  params
}: {
  params: Promise<{
    path?: string[];
  }>;
}) {
  const {
    path
  } = await params;
  return <Portal section={path?.[0] ?? "dashboard"} />;
}

import { isWorkspaceSection } from "@rada/ui-web";
import { notFound } from "next/navigation";

import Portal from "../../portal";

export const dynamic = "force-dynamic";

export default async function Page({
  params,
}: {
  params: Promise<{
    path?: string[];
  }>;
}) {
  const { path } = await params;
  const section = path?.[0] ?? "dashboard";
  if (!isWorkspaceSection(section)) {
    notFound();
  }

  return <Portal section={section} />;
}

import { isWorkspaceSection } from "@rada/ui-web";
import { notFound } from "next/navigation";

export const dynamic = "force-dynamic";

/** Only checks the address; the layout's Portal draws the section. */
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

  return null;
}

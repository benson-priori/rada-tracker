import { Spinner } from "@rada/ui-web";

export default function Loading() {
  return (
    <main className="loading-area">
      <Spinner label="Loading your workspace" />
    </main>
  );
}

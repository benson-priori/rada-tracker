"use client";

import { Button, EmptyState } from "@rada/ui-web";

export default function ErrorBoundary({ reset }: { reset: () => void }) {
  return (
    <main>
      <EmptyState
        title="This page could not be opened"
        detail="Please reload this page. Your saved data has not been changed."
        action={<Button onClick={reset}>Reload page</Button>}
      />
    </main>
  );
}

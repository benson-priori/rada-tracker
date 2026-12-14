"use client";

import { ApiError } from "@rada/api-client";
import type { MembershipOut } from "@rada/contracts";
import { inviteTokenFrom } from "@rada/tenancy";
import { Button, EmptyState, PageTitle, Panel, scopedPath, StatusPill } from "@rada/ui-web";
import { ErrorNotice } from "@rada/ui-web/client";
import Link from "next/link";
import { useEffect, useState } from "react";

import type { OwnerServices } from "../services";

const spent = (error: unknown) => error instanceof ApiError && error.code === "invite_not_found";

export default function Invite({ services }: { services: OwnerServices }) {
  const [read, setRead] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [joined, setJoined] = useState<MembershipOut | null>(null);

  useEffect(() => {
    const found = inviteTokenFrom(window.location.hash);
    if (window.location.hash) {
      window.history.replaceState(
        window.history.state,
        "",
        window.location.pathname + window.location.search,
      );
    }
    if (found) {
      setToken(found);
    }
    setRead(true);
  }, []);

  const accept = async () => {
    if (!token) {
      return;
    }
    setPending(true);
    setError(null);
    try {
      setJoined(await services.members.acceptInvite(token));
      setToken(null);
    } catch (caught) {
      setError(caught);
    } finally {
      setPending(false);
    }
  };

  if (!read) {
    return null;
  }
  if (joined) {
    return (
      <>
        <PageTitle
          eyebrow="Invitation"
          title="You have joined the fleet"
          description="The fleet is now in your account."
        />
        <Panel>
          <div className="panel-body">
            <p>
              Your role: <StatusPill status={joined.role} />
            </p>
            <Link className="rada-button" href={scopedPath("/dashboard", joined.tenant_id)}>
              Open the fleet
            </Link>
          </div>
        </Panel>
      </>
    );
  }
  if (!token) {
    return (
      <EmptyState
        title="No invitation to accept"
        detail="Open the link in your invitation SMS on this device. Each link works once, for the phone number it was sent to."
        action={
          <Link className="rada-button" href="/dashboard">
            Open overview
          </Link>
        }
      />
    );
  }

  return (
    <>
      <PageTitle
        eyebrow="Invitation"
        title="Join a fleet"
        description="A fleet owner has invited you to their business on Rada."
      />
      <Panel>
        <div className="panel-body">
          <p>Accepting adds the fleet to your account, with the role the owner chose.</p>
          {error ? <ErrorNotice error={error} /> : null}
          {spent(error) ? (
            <p>
              If you accepted this invitation before, the fleet is already in your account.{" "}
              <Link href="/dashboard">Open overview</Link>
            </p>
          ) : null}
          <Button disabled={pending || spent(error)} onClick={() => void accept()}>
            {pending ? "Accepting…" : "Accept invitation"}
          </Button>
        </div>
      </Panel>
    </>
  );
}

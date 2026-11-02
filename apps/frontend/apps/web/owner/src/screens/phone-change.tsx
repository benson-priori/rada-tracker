"use client";

import { PhoneChangeInSchema, PhoneVerifyInSchema, type ProfileOut } from "@rada/contracts";
import { Button, Notice, Panel } from "@rada/ui-web";
import { ErrorNotice, useMutation } from "@rada/ui-web/client";
import { type FormEvent, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { SmsStepUp, stepUpRequired, textingCode } from "./sms-step-up";

/** Starting needs a texted code to the current phone; the API answers alike whether or not the new number can take
 * a code, so the code box always follows. */
export function PhoneChange({
  services,
  onChanged,
}: {
  services: OwnerServices;
  onChanged: (profile: ProfileOut) => void;
}) {
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [tried, setTried] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [changed, setChanged] = useState<string | null>(null);
  const begin = useMutation(
    useMemo(() => textingCode(services, services.identity.phoneChange), [services]),
  );
  const verify = useMutation(services.identity.phoneVerify);
  const typed = PhoneChangeInSchema.safeParse({ phone: phone.trim() });
  const entered = PhoneVerifyInSchema.safeParse({ code: code.trim() });
  const start = async () => {
    if (!typed.success) {
      return;
    }
    const result = await begin.run(typed.data.phone);
    if (result.ok) {
      setSentTo(typed.data.phone);
      setCode("");
      setTried(false);
    }
  };
  const ask = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    setChanged(null);
    void start();
  };
  const confirm = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    if (!entered.success) {
      return;
    }
    const result = await verify.run(entered.data.code);
    if (result.ok) {
      setSentTo(null);
      setPhone("");
      setCode("");
      setTried(false);
      setChanged(result.value.phone);
      onChanged(result.value);
    }
  };
  const restart = () => {
    verify.reset();
    begin.reset();
    setSentTo(null);
    setTried(false);
  };

  return (
    <Panel aria-label="Change your phone number">
      <div className="panel-heading">
        <div>
          <h2>Change your phone number</h2>
          <span>Sign-in codes and alerts go to this number</span>
        </div>
      </div>
      <div className="panel-body">
        {changed ? <Notice>Your phone number is now {changed}.</Notice> : null}
        {stepUpRequired(begin.error) ? (
          <SmsStepUp services={services} onVerified={() => void start()} onCancel={restart} />
        ) : sentTo ? (
          <form className="stack" noValidate onSubmit={(event) => void confirm(event)}>
            <Notice>
              If {sentTo} can receive texts, we have sent it a six-digit code. Your current number
              stays until you enter the code.
            </Notice>
            <label>
              Code from the text
              <input
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={code}
                aria-invalid={tried && !entered.success}
                onChange={(event) => setCode(event.target.value)}
              />
            </label>
            {tried && !entered.success ? (
              <Notice tone="error">Enter the six digits from the text.</Notice>
            ) : null}
            {verify.error ? <ErrorNotice error={verify.error} /> : null}
            <Notice tone="warning">
              For 24 hours after the change, security changes on your account are paused.
            </Notice>
            <div className="form-actions">
              <Button className="ghost" disabled={verify.pending} onClick={restart}>
                Use another number
              </Button>
              <Button type="submit" disabled={verify.pending}>
                {verify.pending ? "Checking…" : "Confirm new number"}
              </Button>
            </div>
          </form>
        ) : (
          <form className="stack" noValidate onSubmit={ask}>
            <label>
              New phone number
              <small>A Kenyan mobile number, like 0712 345 678.</small>
              <input
                type="tel"
                autoComplete="tel"
                maxLength={20}
                value={phone}
                aria-invalid={tried && !typed.success}
                onChange={(event) => setPhone(event.target.value)}
              />
            </label>
            {tried && !typed.success ? (
              <Notice tone="error">Enter a Kenyan mobile number, like 0712 345 678.</Notice>
            ) : null}
            {begin.error ? <ErrorNotice error={begin.error} /> : null}
            <Notice>You may first be asked for a code we text to your current number.</Notice>
            <div className="form-actions">
              <Button type="submit" disabled={begin.pending}>
                {begin.pending ? "Sending…" : "Text a code to the new number"}
              </Button>
            </div>
          </form>
        )}
      </div>
    </Panel>
  );
}

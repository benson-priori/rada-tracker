import type { Metadata } from "next";
import Link from "next/link";

import { PublicDocument } from "../../public/document";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Support · Rada" };

export default function Page() {
  return (
    <PublicDocument title="Support">
      <p>For help with the Rada app, the Rada Fundi app or the website:</p>
      <ul>
        <li>
          Email: <a href="mailto:maina@veripay.co.ke">maina@veripay.co.ke</a>
        </li>
        <li>
          Phone: <a href="tel:+254724455511">+254 724 455 511</a>
        </li>
        <li>Hours: [support hours], Kenya time</li>
      </ul>

      <h2>Common questions</h2>
      <h3>I did not get my sign-in code</h3>
      <p>
        Check that the email address is the one your fleet registered, and check your spam or junk
        folder. Wait a minute before asking for a new code.
      </p>
      <h3>A vehicle shows no position</h3>
      <p>
        The tracker may be out of network coverage or without power. Its last known position stays
        on the map. If it lasts more than a day, contact us.
      </p>
      <h3>I lost my phone</h3>
      <p>Contact us so we can remove that phone from your account.</p>
      <h3>How do I delete my account?</h3>
      <p>
        See <Link href="/delete-account">Delete your account</Link>.
      </p>
    </PublicDocument>
  );
}

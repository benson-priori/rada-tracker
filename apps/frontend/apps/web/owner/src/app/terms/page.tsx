import type { Metadata } from "next";
import Link from "next/link";

import { PublicDocument } from "../../public/document";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Terms of use · Rada" };

export default function Page() {
  return (
    <PublicDocument title="Terms of use">
      <p>
        These terms apply to the Rada app, the Rada Fundi app and the Rada website, run by Priori
        Technologies Limited in Kenya. By signing in you agree to them. Last updated: [date].
      </p>

      <h2>Who can use Rada</h2>
      <p>
        Rada is for vehicle owners, fleet staff and technicians whose fleet has an account with us.
        You must be an adult. Keep your PIN and your phone safe, and tell us at once at [support
        email] if you think someone else has used your account.
      </p>

      <h2>The service</h2>
      <p>
        Rada shows where your vehicles are, their trips, alerts and payment records, using trackers
        fitted to the vehicles. Positions and alerts depend on the tracker, the mobile network and
        GPS, so they can be late or missing. Do not rely on Rada alone in an emergency.
      </p>

      <h2>Fees</h2>
      <p>
        The apps are free to download. Tracking plans and their prices are agreed with your fleet:
        [plan terms].
      </p>

      <h2>Acceptable use</h2>
      <p>
        Use Rada only for vehicles you own or are allowed to track, and only within the law. Do not
        try to get into accounts or data that are not yours.
      </p>

      <h2>Your data</h2>
      <p>
        How we use personal data is set out in the <Link href="/privacy">privacy policy</Link>. You
        can delete your account at any time; see{" "}
        <Link href="/delete-account">Delete your account</Link>.
      </p>

      <h2>Ending and changes</h2>
      <p>
        We may suspend an account that breaks these terms. We will tell you in the app before
        material changes to these terms take effect.
      </p>

      <h2>Liability and law</h2>
      <p>[Liability terms to be confirmed.] These terms are governed by the laws of Kenya.</p>
    </PublicDocument>
  );
}

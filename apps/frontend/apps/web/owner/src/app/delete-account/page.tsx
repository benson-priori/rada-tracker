import type { Metadata } from "next";

import { PublicDocument } from "../../public/document";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Delete your account · Rada" };

export default function Page() {
  return (
    <PublicDocument title="Delete your Rada account">
      <p>You can delete your account from inside the Rada app or the Rada Fundi app.</p>
      <ol>
        <li>Open the app and sign in.</li>
        <li>Go to Account and tap “Delete my account”.</li>
        <li>Read what happens, then tap “Yes, delete my account”.</li>
        <li>Confirm it is you when the app asks.</li>
      </ol>

      <h2>What happens</h2>
      <ul>
        <li>You are signed out on every phone straight away.</li>
        <li>
          Rada staff finish the deletion within 30 days: your name, phone number, PIN and devices
          are erased.
        </li>
        <li>
          Payment and billing records are kept as the law requires, without your name or phone
          number.
        </li>
      </ul>
      <p>While the request is open, the app shows the date you asked.</p>

      <h2>If you cannot use the app</h2>
      <p>
        Write to <a href="mailto:maina@veripay.co.ke">maina@veripay.co.ke</a> from a number or
        address we can match to your account, or call{" "}
        <a href="tel:+254724455511">+254 724 455 511</a>. We confirm it is you before we delete
        anything.
      </p>
    </PublicDocument>
  );
}

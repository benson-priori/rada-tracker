import type { Metadata } from "next";
import Link from "next/link";

import { PublicDocument } from "../../public/document";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Privacy policy · Rada" };

export default function Page() {
  return (
    <PublicDocument title="Privacy policy">
      <p>
        This policy covers the Rada app for vehicle owners, the Rada Fundi app for technicians, and
        the Rada website. Priori Technologies Limited, a company in Kenya, runs Rada and decides how
        your personal data is used. We follow Kenya&apos;s Data Protection Act, 2019. Last updated:
        18 December 2026.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li>
          Your name, email address and mobile phone number, to create your account and send sign-in
          codes by email.
        </li>
        <li>The PIN you choose, to protect sign-in on your phone.</li>
        <li>
          A device identifier and a device secret created by the app when you enrol a phone, so only
          your enrolled phones can sign in.
        </li>
        <li>
          A push notification token, only if you turn on alerts, so we can send them to your phone
          through Expo and Apple or Google.
        </li>
        <li>
          For vehicle owners: data from the trackers fitted to your vehicles, such as position,
          trips, ignition and alerts, and records of M-Pesa payments received for your vehicles.
        </li>
        <li>
          For technicians (Rada Fundi): photos you take of an installation with the camera, and your
          phone&apos;s location at the moment you run the position check on a job, sent once to
          compare it with the tracker&apos;s position. The app does not track your location in the
          background.
        </li>
      </ul>
      <p>The apps contain no advertising and no third-party analytics.</p>

      <h2>Why we use it</h2>
      <ul>
        <li>
          To provide the service you or your fleet signed up for: tracking, trips, alerts, reports
          and billing.
        </li>
        <li>To keep accounts secure and prevent fraud.</li>
        <li>To meet our legal duties, for example keeping payment records.</li>
      </ul>

      <h2>Who we share it with</h2>
      <p>
        Only with the providers that run the service for us: hosting (DigitalOcean, in Frankfurt,
        Germany), SMS delivery (Africa&apos;s Talking), push notifications (Expo, Apple, Google) and
        M-Pesa (Safaricom). We do not sell your data. Staff of the fleet that added you can see the
        data that fleet needs.
      </p>

      <h2>How long we keep it</h2>
      <p>
        We keep your account data while your account is open. When you delete your account, staff
        finish the deletion within 30 days. Payment and billing records are kept as the law
        requires, without your name or phone number. Vehicle tracking data is kept for [retention
        period].
      </p>

      <h2>Your rights</h2>
      <p>
        You may ask to be told how we use your data, to see it, to correct it, to object to its use
        and to have it deleted. Write to{" "}
        <a href="mailto:maina@veripay.co.ke">maina@veripay.co.ke</a>. You can delete your account
        yourself; see <Link href="/delete-account">Delete your account</Link>. If you are not
        satisfied with our answer, you may complain to the Office of the Data Protection
        Commissioner.
      </p>

      <h2>Contact</h2>
      <p>
        Priori Technologies Limited, [postal address]. Data protection contact: [data protection
        officer], <a href="mailto:maina@veripay.co.ke">maina@veripay.co.ke</a>.
      </p>
    </PublicDocument>
  );
}

"use client";

import dynamic from "next/dynamic";
import { useParams } from "next/navigation";

// Three.js / R3F only runs in the browser
const SharedView = dynamic(() => import("@/features/present/SharedView"), { ssr: false });

export default function SharedModelPage() {
  const params = useParams<{ token: string }>();
  return params?.token ? <SharedView token={params.token} /> : null;
}

"use client";

import dynamic from "next/dynamic";
import { useParams } from "next/navigation";

// Three.js / R3F only runs in the browser
const CompareView = dynamic(() => import("@/features/present/CompareView"), { ssr: false });

export default function ComparePage() {
  const params = useParams<{ id: string }>();
  return params?.id ? <CompareView projectId={params.id} /> : null;
}

import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ArchiVision — 2D Floor Plan to 3D House Model",
  description:
    "Convert 2D architectural floor plans (JPG, PNG, PDF, DXF) into interactive, customizable 3D house models.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#090b0f] text-slate-100 antialiased">
        {children}
      </body>
    </html>
  );
}

import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Publicus Grants Search MVP",
  description: "Hybrid-scored grants discovery with historical evidence"
};

export default function RootLayout({
  children
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

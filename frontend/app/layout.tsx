import type { Metadata, Viewport } from "next";
import { Hanken_Grotesk } from "next/font/google";
import Nav from "@/components/nav/Nav";
import Providers from "@/lib/query";
import "./globals.css";

// self-hosted at build time: the browser never calls Google
const sans = Hanken_Grotesk({ subsets: ["latin"], weight: ["200", "300", "400", "500", "600"], variable: "--font-sans" });

export const metadata: Metadata = {
  title: { default: "Ledgerlight", template: "%s · Ledgerlight" },
  description: "Upload invoices, receipts, scans and spreadsheets; get checked, searchable data.",
};

export const viewport: Viewport = { themeColor: "#f4f6fb" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={sans.variable}>
      <body>
        <Providers>
          <Nav />
          {children}
        </Providers>
      </body>
    </html>
  );
}

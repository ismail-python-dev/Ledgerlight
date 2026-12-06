"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "motion/react";
import { useState } from "react";
import { UploadQueueProvider } from "./uploadQueue";

export default function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 2_000 } } }),
  );
  return (
    <QueryClientProvider client={client}>
      {/* "user": animations follow the operating system's reduced-motion setting */}
      <MotionConfig reducedMotion="user"><UploadQueueProvider>{children}</UploadQueueProvider></MotionConfig>
    </QueryClientProvider>
  );
}

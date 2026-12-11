"use client";

import { useEffect, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/lib/auth-store";

// The session lives in localStorage, which the server can't read. Render
// nothing until we're in the browser, so the server HTML and the first client
// render always match (no hydration warning, no flash of the login redirect).
const subscribe = () => () => {};
function useIsClient() {
  return useSyncExternalStore(subscribe, () => true, () => false);
}

export default function AuthGuard({
  children,
  adminOnly = false,
}: {
  children: React.ReactNode;
  adminOnly?: boolean;
}) {
  const router = useRouter();
  const isClient = useIsClient();
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const isAdmin = useAuthStore((s) => s.user?.role === "ADMIN");

  useEffect(() => {
    if (!isClient) return;
    if (!isAuthenticated) router.replace("/login");
    else if (adminOnly && !isAdmin) router.replace("/dashboard");
  }, [isClient, isAuthenticated, isAdmin, adminOnly, router]);

  if (!isClient || !isAuthenticated || (adminOnly && !isAdmin)) return null;
  return <>{children}</>;
}

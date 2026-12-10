"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { Eye, EyeOff } from "lucide-react";
import { auth, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function ForgotPasswordPage() {
  return (
    <Suspense>
      <ForgotPasswordContent />
    </Suspense>
  );
}

function ForgotPasswordContent() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const [step, setStep]               = useState<"email" | "reset">("email");
  const [email, setEmail]             = useState(searchParams.get("email") ?? "");
  const [otp, setOtp]                 = useState("");
  const [password, setPassword]       = useState("");
  const [confirm, setConfirm]         = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading]         = useState(false);
  const [cooldown, setCooldown]       = useState(0);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  async function sendCode(e?: React.FormEvent) {
    e?.preventDefault();
    if (!email.trim()) return;
    setLoading(true);
    try {
      const res = await auth.forgotPassword(email.trim());
      toast.success(res.message);
      setStep("reset");
      setCooldown(60);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not send the code");
    } finally {
      setLoading(false);
    }
  }

  async function resetPassword(e: React.FormEvent) {
    e.preventDefault();
    if (otp.length !== 6) { toast.error("Enter the 6-digit code from the email"); return; }
    if (password.length < 8) { toast.error("Password must be at least 8 characters"); return; }
    if (password !== confirm) { toast.error("The two passwords don't match"); return; }

    setLoading(true);
    try {
      const res = await auth.resetPassword(email.trim(), otp, password);
      toast.success(res.message);
      router.replace("/login");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not reset the password");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex flex-col lg:flex-row">
      {/* ── Brand panel ───────────────────────────────────────────── */}
      <div
        className="flex flex-col justify-center items-center text-center p-8 sm:p-10 lg:p-14 lg:w-2/5 xl:w-[42%] relative overflow-hidden gap-6"
        style={{
          background:
            "linear-gradient(150deg, #4A0D0D 0%, #6B1515 30%, #8B2020 60%, #5C1010 100%)",
        }}
      >
        <div className="absolute -top-20 -left-20 w-[300px] h-[300px] lg:w-[450px] lg:h-[450px] rounded-full border border-white/8 pointer-events-none" />
        <div className="absolute -bottom-24 -right-20 w-[350px] h-[350px] lg:w-[500px] lg:h-[500px] rounded-full border border-white/6 pointer-events-none" />

        <img
          src="/logo.png"
          alt="EDU"
          className="relative z-10 w-20 h-20 lg:w-28 lg:h-28 rounded-full object-cover ring-4 ring-white/25 shadow-2xl"
        />
        <div className="relative z-10">
          <h1
            className="text-3xl sm:text-4xl font-bold text-white leading-tight mb-3"
            style={{ fontFamily: "var(--font-montserrat)" }}
          >
            Reset your<br />password
          </h1>
          <p className="text-white/65 text-sm leading-relaxed max-w-[260px] mx-auto">
            We&apos;ll email a 6-digit code to your university address.
          </p>
        </div>
      </div>

      {/* ── Form panel ────────────────────────────────────────────── */}
      <div className="flex-1 flex items-center justify-center px-6 py-10 bg-background">
        <div className="w-full max-w-[400px]">
          <h2
            className="text-3xl font-bold text-foreground mb-1"
            style={{ fontFamily: "var(--font-montserrat)" }}
          >
            {step === "email" ? "Forgot password" : "Choose a new password"}
          </h2>

          {step === "email" ? (
            <>
              <p className="text-muted-foreground text-sm mb-8">
                Enter the email you registered with.
              </p>
              <form onSubmit={sendCode} className="space-y-5">
                <div className="space-y-1.5">
                  <Label htmlFor="email">University Email</Label>
                  <Input
                    id="email"
                    type="email"
                    placeholder="ID@eastdelta.edu.bd"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    autoComplete="email"
                    className="h-11"
                  />
                </div>
                <Button
                  type="submit"
                  className="w-full h-11 text-[15px] font-semibold text-white"
                  style={{ background: "#A53030" }}
                  disabled={loading}
                >
                  {loading ? "Sending…" : "Send reset code"}
                </Button>
              </form>
            </>
          ) : (
            <>
              <p className="text-muted-foreground text-sm mb-8">
                If <span className="text-foreground font-medium">{email}</span> has an account,
                a code is on its way.
              </p>
              <form onSubmit={resetPassword} className="space-y-5">
                <div className="space-y-1.5">
                  <Label htmlFor="otp">6-digit code</Label>
                  <Input
                    id="otp"
                    value={otp}
                    onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    className="h-11 tracking-[0.4em] text-center text-lg font-bold"
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="password">New password</Label>
                  <div className="relative">
                    <Input
                      id="password"
                      type={showPassword ? "text" : "password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      minLength={8}
                      required
                      autoComplete="new-password"
                      className="h-11 pr-11"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute inset-y-0 right-0 flex items-center justify-center w-11 text-muted-foreground hover:text-foreground transition-colors"
                      tabIndex={-1}
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="confirm">Confirm new password</Label>
                  <Input
                    id="confirm"
                    type={showPassword ? "text" : "password"}
                    value={confirm}
                    onChange={(e) => setConfirm(e.target.value)}
                    minLength={8}
                    required
                    autoComplete="new-password"
                    className="h-11"
                  />
                </div>
                <Button
                  type="submit"
                  className="w-full h-11 text-[15px] font-semibold text-white"
                  style={{ background: "#A53030" }}
                  disabled={loading}
                >
                  {loading ? "Saving…" : "Set new password"}
                </Button>
              </form>
              <div className="mt-6 text-center text-sm text-muted-foreground">
                No email?{" "}
                <button
                  type="button"
                  onClick={() => sendCode()}
                  disabled={loading || cooldown > 0}
                  className="text-primary font-semibold hover:underline underline-offset-4 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {cooldown > 0 ? `Resend in ${cooldown}s` : "Send again"}
                </button>
              </div>
            </>
          )}

          <p className="mt-6 text-center text-sm text-muted-foreground">
            Remembered it?{" "}
            <Link href="/login" className="text-primary font-semibold hover:underline underline-offset-4">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}

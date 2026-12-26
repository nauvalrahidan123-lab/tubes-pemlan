"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Check, Eye, EyeOff } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { ApiError } from "@/lib/api";
import { BattleHubLogo } from "@/components/BattleHubLogo";

export default function RegisterPage() {
  const router = useRouter();
  const { register } = useAuth();
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const rules = [
    { label: "8+ karakter", ok: password.length >= 8 },
    { label: "Huruf besar", ok: /[A-Z]/.test(password) },
    { label: "Huruf kecil", ok: /[a-z]/.test(password) },
    { label: "Angka", ok: /\d/.test(password) },
  ];

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await register(username, email, password);
      router.push("/tournaments");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mendaftar akun.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto w-full max-w-sm py-12">
      <div className="surface-panel space-y-6 p-8">
        <div className="flex flex-col items-center gap-4 text-center">
          <BattleHubLogo size="md" />
          <div className="space-y-1">
            <h1 className="text-xl font-semibold tracking-tight text-[#F4F6F8]">Buat Akun Baru</h1>
            <p className="text-xs text-[#9A9FA8]">
              Gabung ke arena turnamen &amp; komunitas BattleHub.
            </p>
          </div>
        </div>

        {error ? (
          <div
            role="alert"
            className="rounded-md border border-[#FF4655]/40 bg-[#FF4655]/10 px-3.5 py-2.5 text-xs text-[#FF858F]"
          >
            {error}
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="reg-username" className="mb-1.5 block text-xs font-medium text-[#9A9FA8]">
              Username
            </label>
            <input
              id="reg-username"
              type="text"
              autoComplete="username"
              required
              minLength={3}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="input-field"
              placeholder="mis. ProPlayer99"
            />
          </div>
          <div>
            <label htmlFor="reg-email" className="mb-1.5 block text-xs font-medium text-[#9A9FA8]">
              Email
            </label>
            <input
              id="reg-email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="input-field"
              placeholder="nama@email.com"
            />
          </div>
          <div>
            <label htmlFor="reg-password" className="mb-1.5 block text-xs font-medium text-[#9A9FA8]">
              Password
            </label>
            <div className="relative">
              <input
                id="reg-password"
                type={showPassword ? "text" : "password"}
                autoComplete="new-password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="input-field pr-10"
                placeholder="Minimal 8 karakter"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? "Sembunyikan password" : "Tampilkan password"}
                className="absolute inset-y-0 right-0 flex items-center px-3 text-[#9A9FA8] hover:text-white"
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
            <div className="mt-2 grid grid-cols-2 gap-1.5">
              {rules.map((rule) => (
                <div
                  key={rule.label}
                  className={`flex items-center gap-1.5 text-[11px] transition-colors ${
                    rule.ok ? "text-[#34D399]" : "text-[#636A75]"
                  }`}
                >
                  <Check className={`h-3 w-3 shrink-0 ${rule.ok ? "opacity-100" : "opacity-35"}`} />
                  <span>{rule.label}</span>
                </div>
              ))}
            </div>
          </div>
          <button type="submit" disabled={submitting} className="btn-primary w-full text-sm">
            {submitting ? "Mendaftar..." : "Daftar & Masuk"}
          </button>
        </form>

        <p className="border-t border-white/[0.07] pt-5 text-center text-xs text-[#636A75]">
          Sudah punya akun?{" "}
          <Link href="/auth/login" className="font-medium text-[#F4F6F8] hover:underline">
            Masuk di sini
          </Link>
        </p>
      </div>
    </div>
  );
}

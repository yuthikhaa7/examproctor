"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { ThemeToggleButton } from "@/lib/theme";
import { ShieldCheck, Mail, Lock, User, ArrowRight, AlertCircle, Loader2, CheckCircle2 } from "lucide-react";

export default function RegisterPage() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const router = useRouter();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);

    try {
      await api.register({ name, email, password });
      setSuccess(true);
      setTimeout(() => {
        router.push("/login");
      }, 2000);
    } catch (err: any) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to register. Please check your inputs.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col justify-center py-12 sm:px-6 lg:px-8 bg-[#eef3f1] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] relative">
      <div className="absolute top-4 right-4 sm:top-6 sm:right-6">
        <ThemeToggleButton />
      </div>
      <div className="sm:mx-auto sm:w-full sm:max-w-md px-4">
        <div className="flex justify-center">
          <div className="w-14 h-14 rounded-2xl bg-[#154c3c] dark:bg-[#1e6b54] flex items-center justify-center text-white shadow-lg">
            <ShieldCheck className="w-8 h-8" />
          </div>
        </div>
        <h2 className="mt-4 text-center text-2xl font-bold tracking-tight text-[#0f241d] dark:text-[#eaf4f0]">
          Create ExamProctor Student Account
        </h2>
        <p className="mt-1 text-center text-sm text-slate-500 dark:text-slate-400">
          Sign up to take proctored examinations and review performance reports
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md px-4 sm:px-0">
        <div className="bg-white dark:bg-[#13221d] py-8 px-6 shadow-sm border border-[#dfe8e4] dark:border-[#1e352e] rounded-3xl sm:px-10">
          {error && (
            <div className="mb-6 p-4 rounded-xl bg-red-50 dark:bg-red-950/50 border border-red-200 dark:border-red-800/60 flex items-start space-x-3 text-red-700 dark:text-red-300 text-sm">
              <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5 text-red-500 dark:text-red-400" />
              <span>{error}</span>
            </div>
          )}

          {success && (
            <div className="mb-6 p-4 rounded-xl bg-[#e3f1ec] dark:bg-[#1e6b54]/30 border border-[#cbe5dc] dark:border-[#1e352e] flex items-start space-x-3 text-[#154c3c] dark:text-[#34d399] text-sm">
              <CheckCircle2 className="w-5 h-5 flex-shrink-0 mt-0.5" />
              <span>Registration successful! Redirecting to sign in page...</span>
            </div>
          )}

          <form className="space-y-5" onSubmit={handleSubmit}>
            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Full Name
              </label>
              <div className="relative rounded-xl shadow-sm">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <User className="h-5 h-5" />
                </div>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="block w-full pl-10 pr-3 py-2.5 border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl leading-5 bg-[#f7faf9] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-[#154c3c] dark:focus:ring-[#34d399] text-sm transition"
                  placeholder="Jane Candidate"
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Email Address
              </label>
              <div className="relative rounded-xl shadow-sm">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Mail className="h-5 h-5" />
                </div>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="block w-full pl-10 pr-3 py-2.5 border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl leading-5 bg-[#f7faf9] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-[#154c3c] dark:focus:ring-[#34d399] text-sm transition"
                  placeholder="jane.student@example.com"
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Password (min 8 characters)
              </label>
              <div className="relative rounded-xl shadow-sm">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Lock className="h-5 h-5" />
                </div>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="block w-full pl-10 pr-3 py-2.5 border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl leading-5 bg-[#f7faf9] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-[#154c3c] dark:focus:ring-[#34d399] text-sm transition"
                  placeholder="••••••••••••"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={isSubmitting || success}
              className="w-full flex justify-center items-center py-2.5 px-4 border border-transparent rounded-full shadow-sm text-sm font-semibold text-white bg-[#154c3c] hover:bg-[#0e382c] dark:bg-[#1e6b54] dark:hover:bg-[#154c3c] focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-[#154c3c] transition-colors disabled:opacity-60"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Creating Account...
                </>
              ) : (
                <>
                  Register
                  <ArrowRight className="w-4 h-4 ml-2" />
                </>
              )}
            </button>
          </form>

          <div className="mt-6 text-center text-sm text-slate-500 dark:text-slate-400">
            Already registered?{" "}
            <Link href="/login" className="font-semibold text-[#154c3c] dark:text-[#34d399] hover:underline">
              Sign in here
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}

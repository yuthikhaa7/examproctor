"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useAuth } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";
import { ThemeToggleButton } from "@/lib/theme";
import { ShieldCheck, Mail, Lock, ArrowRight, AlertCircle, Loader2 } from "lucide-react";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const { login } = useAuth();
  const router = useRouter();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);

    try {
      const res = await api.login({ email, password });
      await login(res.access_token);
      
      const me = await api.getMe();
      if (me.role === "student") router.push("/student");
      else if (me.role === "examiner") router.push("/examiner");
      else if (me.role === "admin") router.push("/admin");
      else router.push("/");
    } catch (err: any) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Invalid email or password. Please try again.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleQuickFill = (demoEmail: string, demoPass: string) => {
    setEmail(demoEmail);
    setPassword(demoPass);
    setError(null);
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
          Sign In to ExamProctor
        </h2>
        <p className="mt-1 text-center text-sm text-slate-500 dark:text-slate-400">
          ExamProctor Platform with Automated AI Proctoring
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

          <form className="space-y-5" onSubmit={handleSubmit}>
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
                  placeholder="candidate@example.com"
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Password
              </label>
              <div className="relative rounded-xl shadow-sm">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Lock className="h-5 h-5" />
                </div>
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="block w-full pl-10 pr-3 py-2.5 border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl leading-5 bg-[#f7faf9] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-[#154c3c] dark:focus:ring-[#34d399] text-sm transition"
                  placeholder="••••••••••••"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full flex justify-center items-center py-2.5 px-4 border border-transparent rounded-full shadow-sm text-sm font-semibold text-white bg-[#154c3c] hover:bg-[#0e382c] dark:bg-[#1e6b54] dark:hover:bg-[#154c3c] focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-[#154c3c] transition-colors disabled:opacity-60"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Authenticating...
                </>
              ) : (
                <>
                  Sign In
                  <ArrowRight className="w-4 h-4 ml-2" />
                </>
              )}
            </button>
          </form>

          {/* Demo Login Quick Fills */}
          <div className="mt-6 pt-6 border-t border-[#dfe8e4] dark:border-[#1e352e]">
            <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2.5">
              Quick Sign In (Test Roles)
            </p>
            <div className="grid grid-cols-2 gap-2 mb-2">
              <button
                type="button"
                onClick={() => handleQuickFill("student@example.com", "StudentPassword123!")}
                className="py-1.5 px-2.5 text-xs font-medium text-blue-700 dark:text-blue-300 bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800/50 rounded-lg hover:bg-blue-100 dark:hover:bg-blue-900/50 transition text-center"
              >
                Student 1
              </button>
              <button
                type="button"
                onClick={() => handleQuickFill("student2@example.com", "StudentPassword123!")}
                className="py-1.5 px-2.5 text-xs font-medium text-blue-700 dark:text-blue-300 bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800/50 rounded-lg hover:bg-blue-100 dark:hover:bg-blue-900/50 transition text-center"
              >
                Student 2
              </button>
              <button
                type="button"
                onClick={() => handleQuickFill("admin@example.com", "AdminPassword123!")}
                className="py-1.5 px-2.5 text-xs font-medium text-purple-700 dark:text-purple-300 bg-purple-50 dark:bg-purple-950/40 border border-purple-200 dark:border-purple-800/50 rounded-lg hover:bg-purple-100 dark:hover:bg-purple-900/50 transition text-center"
              >
                Admin 1
              </button>
              <button
                type="button"
                onClick={() => handleQuickFill("admin2@example.com", "AdminPassword123!")}
                className="py-1.5 px-2.5 text-xs font-medium text-purple-700 dark:text-purple-300 bg-purple-50 dark:bg-purple-950/40 border border-purple-200 dark:border-purple-800/50 rounded-lg hover:bg-purple-100 dark:hover:bg-purple-900/50 transition text-center"
              >
                Admin 2
              </button>
            </div>
            <button
              type="button"
              onClick={() => handleQuickFill("examiner@example.com", "ExaminerPassword123!")}
              className="w-full py-1.5 px-2.5 text-xs font-medium text-[#154c3c] dark:text-[#34d399] bg-[#e3f1ec] dark:bg-[#1e6b54]/30 border border-[#cbe5dc] dark:border-[#1e352e] rounded-lg hover:bg-[#cbe5dc]/60 dark:hover:bg-[#1e6b54]/50 transition text-center"
            >
              Examiner
            </button>
          </div>

          <div className="mt-6 text-center text-sm text-slate-500 dark:text-slate-400">
            Don&apos;t have an account?{" "}
            <Link href="/register" className="font-semibold text-[#154c3c] dark:text-[#34d399] hover:underline">
              Register here
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}

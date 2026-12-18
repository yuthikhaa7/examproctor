"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Navbar } from "@/components/Navbar";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { formatISTDateTime, parseServerTimestamp } from "@/lib/date";
import {
  BookOpen,
  Clock,
  Calendar,
  CheckCircle,
  PlayCircle,
  Award,
  Loader2,
  FileText,
  Search,
  RotateCcw,
  X,
} from "lucide-react";

export default function StudentDashboardPage() {
  const { user, isLoading: authLoading } = useAuth();
  const router = useRouter();

  const [exams, setExams] = useState<any[]>([]);
  const [mySessions, setMySessions] = useState<any[]>([]);
  const [metrics, setMetrics] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeTab, setActiveTab] = useState<"available" | "attempts">("available");

  // Reattempt modal
  const [reattemptTarget, setReattemptTarget] = useState<any | null>(null);
  const [reasonCode, setReasonCode] = useState("technical_disruption");
  const [reattemptNotes, setReattemptNotes] = useState("");
  const [submittingReattempt, setSubmittingReattempt] = useState(false);
  const [reattemptFeedback, setReattemptFeedback] = useState<string | null>(null);

  useEffect(() => {
    if (!authLoading) {
      if (!user) {
        router.push("/login");
      } else if (user.role !== "student") {
        router.push(user.role === "examiner" ? "/examiner" : "/admin");
      } else {
        loadData();
      }
    }
  }, [user, authLoading, router]);

  const loadData = async () => {
    try {
      setLoading(true);
      const [dashData, examsData, sessionsData] = await Promise.all([
        api.getStudentDashboard().catch(() => null),
        api.getExams({ is_published: true }).catch(() => []),
        api.getMyExamSessions().catch(() => []),
      ]);

      if (dashData) setMetrics(dashData.metrics);
      setExams(examsData || []);
      setMySessions(sessionsData || []);
    } catch (err) {
      console.error("Failed to load student dashboard data", err);
    } finally {
      setLoading(false);
    }
  };

  const handleSubmitReattempt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reattemptTarget) return;
    try {
      setSubmittingReattempt(true);
      setReattemptFeedback(null);
      await api.submitReattemptRequest(reattemptTarget.exam_id, {
        reason_code: reasonCode,
        notes: reattemptNotes.trim() || undefined,
        session_id: reattemptTarget.session_id,
      });
      setReattemptTarget(null);
      setReattemptNotes("");
      setReattemptFeedback("Reattempt request submitted for examiner review.");
      await loadData();
    } catch (err: any) {
      setReattemptFeedback(err.message || "Could not submit reattempt request.");
    } finally {
      setSubmittingReattempt(false);
    }
  };

  if (authLoading || loading) {
    return (
      <div className="min-h-screen bg-[#eef3f1] dark:bg-[#09120f] flex flex-col">
        <Navbar />
        <div className="flex-1 flex items-center justify-center">
          <div className="flex items-center space-x-3 text-[#154c3c] dark:text-[#34d399]">
            <Loader2 className="w-6 h-6 animate-spin" />
            <span className="font-medium text-[#0f241d] dark:text-[#eaf4f0]">
              Loading candidate dashboard...
            </span>
          </div>
        </div>
      </div>
    );
  }

  const filteredExams = exams.filter((exam) => {
    const q = searchQuery.toLowerCase();
    return exam.title.toLowerCase().includes(q) || exam.subject.toLowerCase().includes(q);
  });

  const latestSessionByExam = new Map<number, any>();
  for (const s of mySessions) {
    if (!latestSessionByExam.has(s.exam_id)) {
      latestSessionByExam.set(s.exam_id, s);
    }
  }

  return (
    <div className="min-h-screen bg-[#eef3f1] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] flex flex-col">
      <Navbar />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 w-full flex-1">
        {/* Welcome Banner */}
        <div className="bg-gradient-to-br from-[#154c3c] via-[#113d30] to-[#09120f] rounded-3xl p-6 sm:p-8 text-white shadow-lg border border-[#1e6b54]/40 mb-8">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div>
              <span className="inline-block px-3 py-1 rounded-full bg-white/15 text-[#a7dfcb] text-xs font-semibold tracking-wider uppercase mb-2 backdrop-blur-sm">
                Student Examination Portal
              </span>
              <h1 className="text-2xl sm:text-3xl font-bold tracking-tight">
                Welcome back, {user?.name}!
              </h1>
              <p className="text-[#d8ede5] text-sm mt-1 max-w-xl">
                Access scheduled exams, automated proctoring verification, reattempt requests, and detailed performance scorecards.
              </p>
            </div>

            <div className="flex items-center gap-4 bg-white/10 backdrop-blur-md py-3 px-5 rounded-2xl border border-white/20">
              <div className="text-center">
                <div className="text-2xl font-bold tabular-nums">{exams.length}</div>
                <div className="text-xs text-[#b6d7cb]">Published Exams</div>
              </div>
              <div className="w-px h-8 bg-white/20" />
              <div className="text-center">
                <div className="text-2xl font-bold tabular-nums">{metrics?.enrolled_exams || mySessions.length || 0}</div>
                <div className="text-xs text-[#b6d7cb]">Attempts</div>
              </div>
            </div>
          </div>
        </div>

        {reattemptFeedback && (
          <div className="mb-6 p-4 rounded-2xl bg-[#e3f1ec] dark:bg-[#1e6b54]/30 border border-[#cbe5dc] dark:border-[#1e352e] text-xs font-semibold text-[#154c3c] dark:text-[#34d399] flex items-center justify-between">
            <span>{reattemptFeedback}</span>
            <button onClick={() => setReattemptFeedback(null)} className="p-1">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* Search & Tabs */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
          <div className="flex items-center space-x-2 border-b border-[#dfe8e4] dark:border-[#1e352e] pb-2 sm:pb-0">
            <button
              onClick={() => setActiveTab("available")}
              className={`px-4 py-2 font-semibold text-sm rounded-full transition ${
                activeTab === "available"
                  ? "bg-[#154c3c] dark:bg-[#1e6b54] text-white shadow-sm"
                  : "text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-[#13221d]"
              }`}
            >
              Available Examinations ({exams.length})
            </button>
            <button
              onClick={() => setActiveTab("attempts")}
              className={`px-4 py-2 font-semibold text-sm rounded-full transition ${
                activeTab === "attempts"
                  ? "bg-[#154c3c] dark:bg-[#1e6b54] text-white shadow-sm"
                  : "text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-[#13221d]"
              }`}
            >
              My Attempts &amp; Scorecards ({mySessions.length})
            </button>
          </div>

          <div className="relative w-full sm:w-72">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-3" />
            <input
              type="text"
              placeholder="Search by subject or title..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-white dark:bg-[#13221d] border border-[#dfe8e4] dark:border-[#1e352e] rounded-full text-sm text-[#0f241d] dark:text-[#eaf4f0] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-[#154c3c] dark:focus:ring-[#34d399]"
            />
          </div>
        </div>

        {activeTab === "available" ? (
          filteredExams.length === 0 ? (
            <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-12 text-center">
              <BookOpen className="w-12 h-12 text-slate-300 dark:text-slate-600 mx-auto mb-3" />
              <h3 className="text-lg font-semibold text-[#0f241d] dark:text-[#eaf4f0]">
                No examinations found
              </h3>
              <p className="text-sm text-slate-500 dark:text-slate-400 max-w-sm mx-auto mt-1">
                There are currently no published examinations matching your query. Check back later.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {filteredExams.map((exam) => {
                const startDate = parseServerTimestamp(exam.start_time);
                const endDate = parseServerTimestamp(exam.end_time);
                const now = new Date();
                const isExpired = endDate ? now > endDate : false;
                const isUpcoming = startDate ? now < startDate : false;
                const latestSession = latestSessionByExam.get(exam.id);
                const req = latestSession?.latest_reattempt_request;
                const isEnded =
                  latestSession &&
                  (latestSession.submission_status === "submitted" ||
                    ["completed", "timed_out", "terminated"].includes(latestSession.status));
                const approvedReattemptReady =
                  req && ["approved", "approved_with_conditions"].includes(req.status) && !req.consumed_session_id;

                return (
                  <div
                    key={exam.id}
                    className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] hover:border-[#154c3c]/50 dark:hover:border-[#34d399]/50 transition-all p-6 shadow-sm hover:shadow-md flex flex-col justify-between"
                  >
                    <div>
                      <div className="flex items-center justify-between mb-3 gap-2">
                        <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-[#e3f1ec] dark:bg-[#1e6b54]/30 text-[#154c3c] dark:text-[#34d399] border border-[#cbe5dc] dark:border-[#1e352e]">
                          {exam.subject}
                        </span>
                        {exam.results_published ? (
                          <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-[#e3f1ec] dark:bg-[#1e6b54]/40 text-[#154c3c] dark:text-[#34d399] flex items-center gap-1">
                            <CheckCircle className="w-3 h-3" /> Results Published
                          </span>
                        ) : isExpired ? (
                          <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                            Closed
                          </span>
                        ) : isUpcoming ? (
                          <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-[#f5b82e]/20 text-amber-800 dark:text-[#f5b82e]">
                            Upcoming
                          </span>
                        ) : (
                          <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-[#e3f1ec] dark:bg-[#1e6b54]/40 text-[#154c3c] dark:text-[#34d399] flex items-center gap-1.5">
                            <span className="w-2 h-2 rounded-full bg-[#34d399] animate-pulse" /> Live Now
                          </span>
                        )}
                      </div>

                      <h3 className="text-lg font-bold text-[#0f241d] dark:text-[#eaf4f0] mb-2 leading-snug">
                        {exam.title}
                      </h3>

                      <div className="space-y-2 text-xs text-slate-500 dark:text-slate-400 mb-5">
                        <div className="flex items-center gap-2">
                          <Clock className="w-4 h-4 text-slate-400 flex-shrink-0" />
                          <span className="tabular-nums">
                            Duration: <strong className="text-[#0f241d] dark:text-[#eaf4f0]">{exam.duration} minutes</strong>
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <FileText className="w-4 h-4 text-slate-400 flex-shrink-0" />
                          <span className="tabular-nums">
                            Total Questions: <strong className="text-[#0f241d] dark:text-[#eaf4f0]">{exam.total_questions || "Dynamic"}</strong>
                          </span>
                        </div>
                        <div className="flex items-start gap-2">
                          <Calendar className="w-4 h-4 text-slate-400 flex-shrink-0 mt-0.5" />
                          <div className="space-y-0.5">
                            <div>Starts: <strong className="text-[#0f241d] dark:text-[#eaf4f0]">{formatISTDateTime(exam.start_time)}</strong></div>
                            <div>Ends: <strong className="text-[#0f241d] dark:text-[#eaf4f0]">{formatISTDateTime(exam.end_time)}</strong></div>
                          </div>
                        </div>
                      </div>
                    </div>

                    <div className="pt-4 border-t border-[#dfe8e4] dark:border-[#1e352e] flex flex-wrap items-center gap-2">
                      {!isEnded || approvedReattemptReady ? (
                        <Link
                          href={`/exam/${exam.id}`}
                          className="flex-1 py-2.5 px-4 bg-[#154c3c] hover:bg-[#0e382c] dark:bg-[#1e6b54] dark:hover:bg-[#154c3c] text-white font-semibold text-xs sm:text-sm rounded-full text-center transition flex items-center justify-center gap-2 shadow-sm"
                        >
                          <PlayCircle className="w-4 h-4" />
                          {approvedReattemptReady ? "Start Approved Reattempt" : "Take Examination"}
                        </Link>
                      ) : (
                        <>
                          <Link
                            href={`/exam/${exam.id}/results?sessionId=${latestSession.session_id}`}
                            className="flex-1 py-2.5 px-4 bg-[#154c3c] hover:bg-[#0e382c] dark:bg-[#1e6b54] text-white font-semibold text-xs rounded-full text-center transition flex items-center justify-center gap-1.5"
                          >
                            <Award className="w-4 h-4" />
                            {exam.results_published ? "View Scorecard" : "Submission Status"}
                          </Link>
                          {(!req || req.status === "rejected") && (
                            <button
                              type="button"
                              onClick={() => {
                                setReattemptTarget(latestSession);
                                setReattemptFeedback(null);
                              }}
                              className="py-2.5 px-3.5 rounded-full border border-[#dfe8e4] dark:border-[#1e352e] bg-[#f7faf9] dark:bg-[#09120f] text-xs font-semibold text-[#154c3c] dark:text-[#34d399] hover:bg-[#e3f1ec] dark:hover:bg-[#1e352e] inline-flex items-center gap-1"
                            >
                              <RotateCcw className="w-3.5 h-3.5" />
                              Reattempt
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )
        ) : (
          <div className="space-y-4">
            {mySessions.length === 0 ? (
              <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-12 text-center text-sm text-slate-500 dark:text-slate-400">
                You have not started any examination attempts yet.
              </div>
            ) : (
              mySessions.map((s) => {
                const req = s.latest_reattempt_request;
                const isEnded =
                  s.submission_status === "submitted" ||
                  ["completed", "timed_out", "terminated"].includes(s.status);
                const approvedReady =
                  req && ["approved", "approved_with_conditions"].includes(req.status) && !req.consumed_session_id;

                return (
                  <div
                    key={s.session_id}
                    className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-[#e3f1ec] dark:bg-[#1e6b54]/30 text-[#154c3c] dark:text-[#34d399]">
                          Attempt #{s.attempt_number}
                        </span>
                        <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] uppercase">
                          {s.status}
                        </span>
                        {req && (
                          <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-[#f5b82e]/20 text-amber-800 dark:text-[#f5b82e] uppercase">
                            Reattempt: {req.status.replace(/_/g, " ")}
                          </span>
                        )}
                      </div>
                      <h4 className="text-base font-bold text-[#0f241d] dark:text-[#eaf4f0]">
                        {s.exam_title}
                      </h4>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        Started: {formatISTDateTime(s.started_at)}
                        {s.submitted_at ? ` • Ended: ${formatISTDateTime(s.submitted_at)}` : ""}
                        {s.results_published && s.effective_score !== null
                          ? ` • Effective Score (${s.reattempt_scoring_policy.replace(/_/g, " ")}): ${s.effective_score}`
                          : ""}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {approvedReady && (
                        <Link
                          href={`/exam/${s.exam_id}`}
                          className="py-2 px-4 rounded-full bg-[#34d399] text-[#09120f] text-xs font-bold inline-flex items-center gap-1.5"
                        >
                          <PlayCircle className="w-3.5 h-3.5" /> Start Reattempt
                        </Link>
                      )}
                      {isEnded && (
                        <Link
                          href={`/exam/${s.exam_id}/results?sessionId=${s.session_id}`}
                          className="py-2 px-4 rounded-full bg-[#154c3c] dark:bg-[#1e6b54] text-white text-xs font-semibold inline-flex items-center gap-1.5"
                        >
                          <Award className="w-3.5 h-3.5" />
                          {s.results_published ? "Scorecard" : "Status"}
                        </Link>
                      )}
                      {isEnded && (!req || req.status === "rejected") && (
                        <button
                          type="button"
                          onClick={() => setReattemptTarget(s)}
                          className="py-2 px-4 rounded-full border border-[#dfe8e4] dark:border-[#1e352e] bg-[#f7faf9] dark:bg-[#09120f] text-xs font-semibold text-[#154c3c] dark:text-[#34d399] inline-flex items-center gap-1.5"
                        >
                          <RotateCcw className="w-3.5 h-3.5" /> Request Reattempt
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        )}
      </main>

      {/* Reattempt Request Modal */}
      {reattemptTarget && (
        <div className="fixed inset-0 bg-[#09120f]/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#13221d] border border-[#dfe8e4] dark:border-[#1e352e] rounded-3xl max-w-md w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-bold text-[#0f241d] dark:text-[#eaf4f0]">
                Request Examination Reattempt
              </h3>
              <button onClick={() => setReattemptTarget(null)} className="p-1 text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Exam: <strong>{reattemptTarget.exam_title}</strong> (Attempt #{reattemptTarget.attempt_number || 1}, Session #{reattemptTarget.session_id})
            </p>
            <form onSubmit={handleSubmitReattempt} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                  Reason
                </label>
                <select
                  value={reasonCode}
                  onChange={(e) => setReasonCode(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] text-xs text-[#0f241d] dark:text-[#eaf4f0]"
                >
                  <option value="technical_disruption">Technical disruption (network/power/device)</option>
                  <option value="accidental_window_blur_or_fullscreen_exit">Accidental window blur or fullscreen exit</option>
                  <option value="proctoring_false_positive">Proctoring false positive</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                  Optional Notes for Examiner
                </label>
                <textarea
                  rows={3}
                  value={reattemptNotes}
                  onChange={(e) => setReattemptNotes(e.target.value)}
                  placeholder="Describe what happened..."
                  className="w-full p-3 rounded-xl bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] text-xs text-[#0f241d] dark:text-[#eaf4f0]"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setReattemptTarget(null)}
                  className="py-2 px-4 rounded-full border border-[#dfe8e4] dark:border-[#1e352e] text-xs font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submittingReattempt}
                  className="py-2 px-5 rounded-full bg-[#154c3c] dark:bg-[#1e6b54] text-white text-xs font-semibold"
                >
                  {submittingReattempt ? "Submitting..." : "Submit Request"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  Bookmark,
  BookOpenCheck,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Download,
  FileText,
  GraduationCap,
  Layers,
  Loader2,
  Pencil,
  RefreshCw,
  Save,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useToast } from "../contexts/ToastContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import {
  addBookmarkApi,
  deleteBookmarkApi,
  deleteExamMaterialApi,
  downloadExamPdf,
  fetchBookmarksApi,
  fetchExamMaterialDetailApi,
  fetchExamMaterialsApi,
  fetchExamPrepStatus,
  fetchExamProgressApi,
  fetchMockTestsApi,
  fetchQuestionBankDetailApi,
  fetchQuestionBanksApi,
  generateExamQuestionsApi,
  generateMockTestApi,
  regenerateQuestionBankApi,
  setQuestionCompletedApi,
  submitMockTestApi,
  updateExamTopicsApi,
  uploadExamMaterialApi,
} from "../services/examPrepApi";
import type {
  BookmarkItemResponse,
  ExamMaterialDetailResponse,
  ExamMaterialResponse,
  ExamPrepStatusResponse,
  ExamProgressSummaryResponse,
  ExamQuestionBankDetailResponse,
  ExamQuestionBankSummaryResponse,
  ExamQuestionType,
  ExamTopicItem,
  MockTestAttemptResponse,
  MockTestResponse,
} from "../types/examPrep";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { LanguageSelector } from "../components/common/LanguageSelector";
import { StructuredMarkdown } from "../components/common/StructuredMarkdown";
import { SnapToQuiz } from "../components/exam/SnapToQuiz";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

type TabId = "overview" | "materials" | "questions" | "mock" | "progress" | "snap";

const QUESTION_TYPES: Array<{ value: ExamQuestionType; label: string }> = [
  { value: "important", label: "Important Questions" },
  { value: "2_mark", label: "2-Mark Q&A" },
  { value: "5_mark", label: "5-Mark Q&A" },
  { value: "10_mark", label: "10-Mark Q&A" },
  { value: "mcq", label: "MCQs" },
  { value: "viva", label: "Viva Questions" },
  { value: "revision_notes", label: "Revision Notes" },
];

const BRANCHES = ["CSE", "IT", "ECE", "EEE", "Mechanical", "Civil", "Other"];
const EXAM_TYPES = ["Internal", "Mid Examination", "Semester Examination", "General Practice"] as const;

function priorityBadge(priority: string): string {
  if (priority === "High Priority") {
    return "border-red-200 bg-red-50 text-red-700 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300";
  }
  if (priority === "Medium Priority") {
    return "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300";
  }
  return "border-surface-border bg-surface-subtle text-ink-secondary";
}

export default function ExamPrep() {
  useDocumentTitle("AI Exam Preparation");
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();
  const { pushToast } = useToast();
  const fileRef = useRef<HTMLInputElement>(null);

  const [tab, setTab] = useState<TabId>("overview");
  const [status, setStatus] = useState<ExamPrepStatusResponse | null>(null);
  const [materials, setMaterials] = useState<ExamMaterialResponse[]>([]);
  const [banks, setBanks] = useState<ExamQuestionBankSummaryResponse[]>([]);
  const [mockTests, setMockTests] = useState<MockTestResponse[]>([]);
  const [bookmarks, setBookmarks] = useState<BookmarkItemResponse[]>([]);
  const [progress, setProgress] = useState<ExamProgressSummaryResponse | null>(null);
  const [loadingInit, setLoadingInit] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);

  // Upload form
  const [branch, setBranch] = useState("CSE");
  const [semester, setSemester] = useState("");
  const [subjectName, setSubjectName] = useState("");
  const [subjectCode, setSubjectCode] = useState("");
  const [examType, setExamType] = useState<(typeof EXAM_TYPES)[number]>("Semester Examination");
  const [uploading, setUploading] = useState(false);
  const [selectedMaterial, setSelectedMaterial] = useState<ExamMaterialDetailResponse | null>(null);
  const [editingTopics, setEditingTopics] = useState(false);
  const [topicDraft, setTopicDraft] = useState<ExamTopicItem[]>([]);
  const [savingTopics, setSavingTopics] = useState(false);

  // Question generation
  const [genMaterialId, setGenMaterialId] = useState("");
  const [genUnit, setGenUnit] = useState<string>("all");
  const [genType, setGenType] = useState<ExamQuestionType>("important");
  const [genCount, setGenCount] = useState(5);
  const [generating, setGenerating] = useState(false);
  const [activeBank, setActiveBank] = useState<ExamQuestionBankDetailResponse | null>(null);
  const [regenerating, setRegenerating] = useState(false);

  // Mock test runner
  const [mockMatId, setMockMatId] = useState("");
  const [mockUnit, setMockUnit] = useState("all");
  const [mockDifficulty, setMockDifficulty] = useState<"Easy" | "Medium" | "Hard">("Medium");
  const [mockCount, setMockCount] = useState(5);
  const [mockTypes, setMockTypes] = useState<Array<"mcq" | "2_mark" | "5_mark" | "10_mark" | "viva">>(["mcq", "2_mark"]);
  const [buildingTest, setBuildingTest] = useState(false);
  const [mockError, setMockError] = useState<string | null>(null);
  const [activeTest, setActiveTest] = useState<MockTestResponse | null>(null);
  const [testAnswers, setTestAnswers] = useState<Record<string, string>>({});
  const [submittingTest, setSubmittingTest] = useState(false);
  const [attemptResult, setAttemptResult] = useState<MockTestAttemptResponse | null>(null);

  const loadAll = useCallback(async () => {
    if (!accessToken) return;
    setLoadingInit(true);
    setPageError(null);
    try {
      const [mats, qbs, mts, bms, prog] = await Promise.all([
        fetchExamMaterialsApi(accessToken),
        fetchQuestionBanksApi(accessToken),
        fetchMockTestsApi(accessToken),
        fetchBookmarksApi(accessToken),
        fetchExamProgressApi(accessToken),
      ]);
      setMaterials(mats);
      setBanks(qbs);
      setMockTests(mts);
      setBookmarks(bms);
      setProgress(prog);
      const firstReady = mats.find((m) => m.status === "ready");
      if (firstReady) {
        setGenMaterialId((prev) => prev || firstReady.id);
        setMockMatId((prev) => prev || firstReady.id);
      }
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Could not load Exam Preparation workspace.");
    } finally {
      setLoadingInit(false);
    }
  }, [accessToken]);

  useEffect(() => {
    fetchExamPrepStatus().then(setStatus).catch(() => setStatus(null));
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleUploadMaterial = async (file: File | null) => {
    if (!file || !accessToken) return;
    setUploading(true);
    setPageError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("degree", "BTech");
      if (branch) fd.append("branch", branch);
      if (semester.trim()) fd.append("semester", semester.trim());
      if (subjectName.trim()) fd.append("subject_name", subjectName.trim());
      if (subjectCode.trim()) fd.append("subject_code", subjectCode.trim());
      fd.append("exam_type", examType);

      const created = await uploadExamMaterialApi(accessToken, fd);
      setSelectedMaterial(created);
      setTopicDraft(created.topics);
      setMaterials((prev) => [created, ...prev.filter((m) => m.id !== created.id)]);
      if (created.status === "ready") {
        setGenMaterialId(created.id);
        setMockMatId(created.id);
        pushToast({
          title: "Study material analyzed",
          description: `${created.title}: ${created.outline.length} unit(s) detected.`,
          variant: "success",
        });
      } else {
        pushToast({
          title: "Analysis failed",
          description: created.error_message || "Could not extract readable text.",
          variant: "error",
        });
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Material upload failed.";
      setPageError(msg);
      pushToast({ title: "Upload failed", description: msg, variant: "error" });
    } finally {
      setUploading(false);
    }
  };

  const handleSelectMaterial = async (id: string) => {
    if (!accessToken) return;
    try {
      const detail = await fetchExamMaterialDetailApi(accessToken, id);
      setSelectedMaterial(detail);
      setTopicDraft(detail.topics);
      setEditingTopics(false);
      setTab("materials");
    } catch (err) {
      pushToast({
        title: "Could not load material",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    }
  };

  const handleSaveTopics = async () => {
    if (!accessToken || !selectedMaterial) return;
    setSavingTopics(true);
    try {
      const saved = await updateExamTopicsApi(accessToken, selectedMaterial.id, topicDraft);
      setSelectedMaterial({ ...selectedMaterial, topics: saved });
      setTopicDraft(saved);
      setEditingTopics(false);
      pushToast({ title: "Units & topics updated", variant: "success" });
    } catch (err) {
      pushToast({
        title: "Failed to save units",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setSavingTopics(false);
    }
  };

  const handleDeleteMaterial = async (id: string) => {
    if (!accessToken) return;
    try {
      await deleteExamMaterialApi(accessToken, id);
      setMaterials((prev) => prev.filter((m) => m.id !== id));
      if (selectedMaterial?.id === id) setSelectedMaterial(null);
      pushToast({ title: "Material deleted", variant: "success" });
      void loadAll();
    } catch (err) {
      pushToast({
        title: "Delete failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    }
  };

  const handleGenerateBank = async (e: FormEvent) => {
    e.preventDefault();
    if (!accessToken || !genMaterialId) return;
    setGenerating(true);
    setPageError(null);
    try {
      const mat = materials.find((m) => m.id === genMaterialId);
      const unitNum = genUnit === "all" ? null : Number(genUnit);
      const unitObj = mat?.outline.find((u) => u.unit_number === unitNum);
      const bank = await generateExamQuestionsApi(accessToken, {
        material_id: genMaterialId,
        question_type: genType,
        count: genCount,
        unit_number: unitNum,
        unit_title: unitObj?.unit_title ?? null,
        language_preference: language,
        exam_type: examType,
      });
      setActiveBank(bank);
      setBanks((prev) => [bank, ...prev.filter((b) => b.id !== bank.id)]);
      if (bank.insufficient_evidence) {
        pushToast({
          title: "Insufficient source content",
          description: "The uploaded excerpt did not contain enough evidence for this request.",
          variant: "info",
        });
      } else {
        pushToast({
          title: "Question bank generated",
          description: `${bank.question_count} grounded question(s) ready.`,
          variant: "success",
        });
      }
      void fetchExamProgressApi(accessToken).then(setProgress).catch(() => {});
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Generation failed.";
      setPageError(msg);
      pushToast({ title: "Generation failed", description: msg, variant: "error" });
    } finally {
      setGenerating(false);
    }
  };

  const handleOpenBank = async (bankId: string) => {
    if (!accessToken) return;
    try {
      const detail = await fetchQuestionBankDetailApi(accessToken, bankId);
      setActiveBank(detail);
      setTab("questions");
    } catch (err) {
      pushToast({
        title: "Could not open bank",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    }
  };

  const handleRegenerateBank = async () => {
    if (!accessToken || !activeBank) return;
    setRegenerating(true);
    try {
      const updated = await regenerateQuestionBankApi(accessToken, activeBank.id);
      setActiveBank(updated);
      pushToast({ title: "Question bank regenerated", variant: "success" });
    } catch (err) {
      pushToast({
        title: "Regenerate failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setRegenerating(false);
    }
  };

  const handleToggleComplete = async (qId: string, nextVal: boolean) => {
    if (!accessToken || !activeBank) return;
    try {
      const updated = await setQuestionCompletedApi(accessToken, qId, nextVal);
      setActiveBank({
        ...activeBank,
        questions: activeBank.questions.map((q) => (q.id === qId ? updated : q)),
      });
      void fetchExamProgressApi(accessToken).then(setProgress).catch(() => {});
    } catch {
      pushToast({ title: "Could not update status", variant: "error" });
    }
  };

  const handleToggleBookmark = async (qId: string, isBookmarked: boolean) => {
    if (!accessToken || !activeBank) return;
    try {
      if (isBookmarked) {
        const existing = bookmarks.find((b) => b.question_id === qId);
        if (existing) await deleteBookmarkApi(accessToken, existing.id);
        setBookmarks((prev) => prev.filter((b) => b.question_id !== qId));
      } else {
        const created = await addBookmarkApi(accessToken, qId);
        setBookmarks((prev) => [created, ...prev.filter((b) => b.id !== created.id)]);
      }
      setActiveBank({
        ...activeBank,
        questions: activeBank.questions.map((q) =>
          q.id === qId ? { ...q, is_bookmarked: !isBookmarked } : q
        ),
      });
    } catch {
      pushToast({ title: "Bookmark update failed", variant: "error" });
    }
  };

  const handleGenerateMockTest = async (e: FormEvent) => {
    e.preventDefault();
    if (!accessToken || !mockMatId || mockTypes.length === 0) return;
    setBuildingTest(true);
    setMockError(null);
    setAttemptResult(null);
    setTestAnswers({});
    try {
      const test = await generateMockTestApi(accessToken, {
        material_id: mockMatId,
        unit_number: mockUnit === "all" ? null : Number(mockUnit),
        difficulty: mockDifficulty,
        question_count: mockCount,
        question_types: mockTypes,
        language_preference: language,
      });
      setActiveTest(test);
      setMockTests((prev) => [test, ...prev.filter((t) => t.id !== test.id)]);
      pushToast({ title: "Mock test ready", variant: "success" });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not create mock test.";
      setMockError(msg);
      pushToast({
        title: "Could not create mock test",
        description: msg,
        variant: "error",
      });
    } finally {
      setBuildingTest(false);
    }
  };

  const handleSubmitMockTest = async () => {
    if (!accessToken || !activeTest) return;
    setSubmittingTest(true);
    try {
      const res = await submitMockTestApi(accessToken, activeTest.id, testAnswers);
      setAttemptResult(res);
      pushToast({
        title: `Test evaluated: ${res.total_score}/${res.max_score}`,
        variant: "success",
      });
      void fetchExamProgressApi(accessToken).then(setProgress).catch(() => {});
    } catch (err) {
      pushToast({
        title: "Evaluation failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setSubmittingTest(false);
    }
  };

  const readyMaterials = materials.filter((m) => m.status === "ready");
  const activeGenMaterial = materials.find((m) => m.id === genMaterialId);
  const activeMockMaterial = materials.find((m) => m.id === mockMatId);

  const toggleMockType = (t: "mcq" | "2_mark" | "5_mark" | "10_mark" | "viva") => {
    setMockTypes((prev) => (prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]));
  };

  return (
    <div className="space-y-6 pb-10">
      <ModuleHeader
        icon={BookOpenCheck}
        title="AI Exam Preparation"
        teluguTitle="పరీక్షల సిద్ధత సహాయకుడు (BTech)"
        badge={status?.ai_configured ? `Live · ${status.ai_provider}` : "Setup required"}
        subtitle="Upload BTech PDFs, lecture notes, or slides to generate unit-wise 2/5/10-mark answers, MCQs, viva prep, revision notes, and mock exams."
      />

      {status && !status.ai_configured && (
        <StatusBanner
          tone="warning"
          title="AI provider key not configured"
          description={
            status.missing_env_vars.length > 0
              ? `Set ${status.missing_env_vars.join(", ")} in backend/.env to generate grounded questions and evaluate descriptive mock-test answers.`
              : "AI generation is not currently configured on the server to generate grounded questions or evaluate descriptive mock-test answers."
          }
        />
      )}

      {pageError && <ErrorState title="Exam Preparation notice" message={pageError} />}

      {/* Tab Navigation */}
      <div
        role="tablist"
        aria-label="Exam preparation sections"
        className="flex flex-wrap gap-1.5 rounded-2xl border border-surface-border bg-surface-card p-1.5 shadow-sm"
      >
        {(
          [
            { id: "overview", label: "Dashboard", icon: GraduationCap },
            { id: "materials", label: "Upload & Units", icon: Layers },
            { id: "questions", label: "Question Banks", icon: FileText },
            { id: "mock", label: "Mock Tests", icon: ClipboardCheck },
            { id: "progress", label: "Saved & Progress", icon: Bookmark },
            { id: "snap", label: "Snap-to-Quiz", icon: Camera },
          ] as const
        ).map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors sm:text-sm ${
              tab === id
                ? "bg-brand-primary text-white shadow-sm"
                : "text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
            }`}
          >
            <Icon className="h-4 w-4" aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>

      {/* TAB 1: DASHBOARD */}
      {tab === "snap" && <SnapToQuiz />}

      {tab === "overview" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <div>
              <h2 className="text-lg font-bold text-ink-primary">Welcome to BTech Exam Prep</h2>
              <p className="mt-1 text-sm text-ink-secondary">
                All questions, MCQs, and revision notes are strictly grounded in your uploaded PDFs with page citations.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setTab("materials")}
              className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-hover"
            >
              <UploadCloud className="h-4 w-4" aria-hidden="true" />
              Upload Study Material
            </button>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {[
              { label: "Study Materials", value: progress?.total_materials ?? materials.length },
              { label: "Question Banks", value: progress?.total_question_banks ?? banks.length },
              { label: "Completed / Total Qs", value: `${progress?.completed_questions ?? 0} / ${progress?.total_questions ?? 0}` },
              { label: "Saved Questions", value: progress?.bookmarked_questions ?? bookmarks.length },
              {
                label: "Avg Mock Score",
                value:
                  progress?.average_score_percent !== null && progress?.average_score_percent !== undefined
                    ? `${progress.average_score_percent.toFixed(1)}%`
                    : "—",
              },
            ].map((card) => (
              <div
                key={card.label}
                className="rounded-2xl border border-surface-border bg-surface-card p-4 shadow-sm"
              >
                <p className="text-xs text-ink-secondary">{card.label}</p>
                <p className="mt-1 text-xl font-bold text-ink-primary">{card.value}</p>
              </div>
            ))}
          </div>

          {loadingInit ? (
            <LoadingSkeleton lines={4} />
          ) : (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <section className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-3">
                <h3 className="text-sm font-semibold text-ink-primary">Recent Study Materials</h3>
                {materials.length === 0 ? (
                  <p className="text-xs text-ink-secondary">No materials uploaded yet.</p>
                ) : (
                  <ul className="space-y-2">
                    {materials.slice(0, 5).map((m) => (
                      <li key={m.id}>
                        <button
                          type="button"
                          onClick={() => void handleSelectMaterial(m.id)}
                          className="flex w-full items-center justify-between rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-left text-xs hover:border-brand-primary"
                        >
                          <span className="truncate font-semibold text-ink-primary">
                            {m.subject_name || m.title}
                          </span>
                          <span className="ml-2 shrink-0 text-ink-secondary">
                            {m.page_count ? `${m.page_count} pg · ` : ""}
                            {m.status}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-3">
                <h3 className="text-sm font-semibold text-ink-primary">Recent Question Banks</h3>
                {banks.length === 0 ? (
                  <p className="text-xs text-ink-secondary">No question banks generated yet.</p>
                ) : (
                  <ul className="space-y-2">
                    {banks.slice(0, 5).map((b) => (
                      <li key={b.id}>
                        <button
                          type="button"
                          onClick={() => void handleOpenBank(b.id)}
                          className="flex w-full items-center justify-between rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-left text-xs hover:border-brand-primary"
                        >
                          <span className="truncate font-semibold text-ink-primary">{b.title}</span>
                          <span className="ml-2 shrink-0 text-ink-secondary">
                            {b.question_count} Qs
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              <section className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-3 lg:col-span-2">
                <h3 className="text-sm font-semibold text-ink-primary">Recently Generated Mock Tests</h3>
                {mockTests.length === 0 ? (
                  <p className="text-xs text-ink-secondary">No mock tests generated yet.</p>
                ) : (
                  <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    {mockTests.slice(0, 6).map((mt) => (
                      <li key={mt.id}>
                        <button
                          type="button"
                          onClick={() => {
                            setActiveTest(mt);
                            setAttemptResult(null);
                            setTestAnswers({});
                            setTab("mock");
                          }}
                          className="flex w-full items-center justify-between rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-left text-xs hover:border-brand-primary"
                        >
                          <span className="truncate font-semibold text-ink-primary">{mt.title}</span>
                          <span className="ml-2 shrink-0 text-ink-secondary">
                            {mt.total_marks}m · {mt.difficulty}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: UPLOAD & ANALYSIS */}
      {tab === "materials" && (
        <div className="space-y-6">
          <section className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm space-y-5">
            <h2 className="text-base font-semibold text-ink-primary">Upload BTech Study Material</h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div>
                <label htmlFor="ex-branch" className="block text-xs font-medium text-ink-secondary">Branch</label>
                <select id="ex-branch" value={branch} onChange={(e) => setBranch(e.target.value)} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  {BRANCHES.map((b) => <option key={b} value={b}>{b}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="ex-sem" className="block text-xs font-medium text-ink-secondary">Semester (optional)</label>
                <input id="ex-sem" type="text" value={semester} onChange={(e) => setSemester(e.target.value)} placeholder="e.g., Sem 5" className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm" />
              </div>
              <div>
                <label htmlFor="ex-subj" className="block text-xs font-medium text-ink-secondary">Subject (auto-detected)</label>
                <input id="ex-subj" type="text" value={subjectName} onChange={(e) => setSubjectName(e.target.value)} placeholder="e.g., Machine Learning" className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm" />
              </div>
              <div>
                <label htmlFor="ex-code" className="block text-xs font-medium text-ink-secondary">Code (optional)</label>
                <input id="ex-code" type="text" value={subjectCode} onChange={(e) => setSubjectCode(e.target.value)} placeholder="e.g., CS301PC" className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm" />
              </div>
              <div>
                <label htmlFor="ex-type" className="block text-xs font-medium text-ink-secondary">Exam Type</label>
                <select id="ex-type" value={examType} onChange={(e) => setExamType(e.target.value as (typeof EXAM_TYPES)[number])} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  {EXAM_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
              </div>
            </div>

            <div className="rounded-xl border-2 border-dashed border-surface-border bg-surface-bg p-6 text-center">
              <input
                ref={fileRef}
                type="file"
                accept=".pdf,.docx,.pptx,.txt"
                className="sr-only"
                onChange={(e) => {
                  const file = e.target.files?.[0] ?? null;
                  void handleUploadMaterial(file);
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                disabled={uploading}
                onClick={() => fileRef.current?.click()}
                className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50"
              >
                {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <UploadCloud className="h-4 w-4" />}
                {uploading ? "Extracting & Analyzing…" : "Choose PDF / DOCX / PPTX / TXT"}
              </button>
              <p className="mt-2 text-xs text-ink-secondary">
                Max {status?.max_upload_size_mb ?? 20} MB · Scanned image-only PDFs are flagged honestly for OCR.
              </p>
            </div>
          </section>

          {materials.length > 0 && (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
              <ul className="space-y-2.5 lg:col-span-5">
                {materials.map((m) => (
                  <li key={m.id} className={`rounded-2xl border bg-surface-card p-4 shadow-sm ${selectedMaterial?.id === m.id ? "border-brand-primary" : "border-surface-border"}`}>
                    <div className="flex items-start justify-between gap-2">
                      <button type="button" onClick={() => void handleSelectMaterial(m.id)} className="min-w-0 flex-1 text-left">
                        <p className="truncate text-sm font-semibold text-ink-primary">{m.subject_name || m.title}</p>
                        <p className="text-xs text-ink-secondary">{m.degree} · {m.branch || "General"} · {m.page_count ?? "—"} pg · {m.outline.length} unit(s)</p>
                      </button>
                      <button type="button" onClick={() => void handleDeleteMaterial(m.id)} aria-label={`Delete ${m.title}`} className="rounded-lg p-1.5 text-ink-secondary hover:bg-red-50 hover:text-red-600">
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                    {m.error_message && (
                      <p className="mt-2 text-xs text-red-600 dark:text-red-400">{m.error_message}</p>
                    )}
                  </li>
                ))}
              </ul>

              <div className="lg:col-span-7">
                {selectedMaterial ? (
                  <section className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-4">
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-surface-border pb-3">
                      <div>
                        <h3 className="text-base font-bold text-ink-primary">{selectedMaterial.subject_name || selectedMaterial.title}</h3>
                        <p className="text-xs text-ink-secondary">{selectedMaterial.analysis_summary}</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => setEditingTopics((v) => !v)}
                        className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-3 py-1.5 text-xs font-medium text-ink-secondary hover:text-ink-primary"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                        {editingTopics ? "Cancel Edit" : "Edit Units"}
                      </button>
                    </div>

                    {editingTopics ? (
                      <div className="space-y-2">
                        {topicDraft.map((t, idx) => (
                          <div key={idx} className="grid grid-cols-12 gap-2">
                            <input
                              type="number"
                              min={1}
                              value={t.unit_number}
                              onChange={(e) =>
                                setTopicDraft((prev) =>
                                  prev.map((row, i) => (i === idx ? { ...row, unit_number: Number(e.target.value) || 1 } : row))
                                )
                              }
                              className="col-span-2 h-8 rounded-lg border border-surface-border bg-surface-bg px-2 text-xs"
                            />
                            <input
                              type="text"
                              value={t.unit_title}
                              onChange={(e) =>
                                setTopicDraft((prev) =>
                                  prev.map((row, i) => (i === idx ? { ...row, unit_title: e.target.value } : row))
                                )
                              }
                              className="col-span-5 h-8 rounded-lg border border-surface-border bg-surface-bg px-2 text-xs"
                            />
                            <input
                              type="text"
                              value={t.topic_name}
                              onChange={(e) =>
                                setTopicDraft((prev) =>
                                  prev.map((row, i) => (i === idx ? { ...row, topic_name: e.target.value } : row))
                                )
                              }
                              className="col-span-5 h-8 rounded-lg border border-surface-border bg-surface-bg px-2 text-xs"
                            />
                          </div>
                        ))}
                        <button
                          type="button"
                          disabled={savingTopics}
                          onClick={() => void handleSaveTopics()}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-brand-primary px-4 py-2 text-xs font-semibold text-white"
                        >
                          <Save className="h-3.5 w-3.5" />
                          {savingTopics ? "Saving…" : "Save Edited Units"}
                        </button>
                      </div>
                    ) : (
                      <div className="space-y-3 text-xs">
                        {selectedMaterial.outline.map((u) => (
                          <div key={u.unit_number} className="rounded-xl border border-surface-border bg-surface-bg p-3">
                            <p className="font-semibold text-brand-primary">
                              {u.unit_title}
                              {u.page_start !== null && ` (Pages ${u.page_start}–${u.page_end ?? u.page_start})`}
                            </p>
                            {u.topics.length > 0 && (
                              <p className="mt-1 text-ink-secondary">{u.topics.join(" · ")}</p>
                            )}
                          </div>
                        ))}
                        {selectedMaterial.formulas.length > 0 && (
                          <div className="rounded-xl border border-surface-border bg-surface-bg p-3">
                            <p className="font-semibold text-ink-primary">Extracted Formulas ({selectedMaterial.formulas.length})</p>
                            <ul className="mt-1 space-y-1 font-mono text-[11px] text-ink-secondary">
                              {selectedMaterial.formulas.slice(0, 6).map((f, i) => (
                                <li key={i}>{f.expression}{f.page ? ` (p.${f.page})` : ""}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                  </section>
                ) : (
                  <EmptyState icon={Layers} title="Select a study material" description="Click any uploaded material to inspect its unit outline, definitions, formulas, and topics." />
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: QUESTION BANKS */}
      {tab === "questions" && (
        <div className="space-y-6">
          <form onSubmit={handleGenerateBank} className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base font-semibold text-ink-primary">Generate Source-Grounded Question Bank</h2>
              <LanguageSelector value={language} onChange={setLanguage} size="sm" />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <label htmlFor="gen-mat" className="block text-xs font-medium text-ink-secondary">Study Material</label>
                <select id="gen-mat" value={genMaterialId} onChange={(e) => { setGenMaterialId(e.target.value); setGenUnit("all"); }} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  <option value="">Select material…</option>
                  {readyMaterials.map((m) => <option key={m.id} value={m.id}>{m.subject_name || m.title}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="gen-unit" className="block text-xs font-medium text-ink-secondary">Unit / Scope</label>
                <select id="gen-unit" value={genUnit} onChange={(e) => setGenUnit(e.target.value)} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  <option value="all">Entire Document</option>
                  {activeGenMaterial?.outline.map((u) => (
                    <option key={u.unit_number} value={String(u.unit_number)}>{u.unit_title}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="gen-type" className="block text-xs font-medium text-ink-secondary">Format</label>
                <select id="gen-type" value={genType} onChange={(e) => setGenType(e.target.value as ExamQuestionType)} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  {QUESTION_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="gen-count" className="block text-xs font-medium text-ink-secondary">Count (1–12)</label>
                <input id="gen-count" type="number" min={1} max={12} value={genCount} onChange={(e) => setGenCount(Number(e.target.value) || 5)} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm" />
              </div>
            </div>
            <button
              type="submit"
              disabled={generating || !genMaterialId || (status !== null && !status.ai_configured)}
              className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50"
            >
              {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
              {generating ? "Generating from PDF…" : "Generate Question Bank"}
            </button>
          </form>

          {generating && <LoadingSkeleton lines={5} />}

          {activeBank && (
            <section className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-surface-border bg-surface-card p-4">
                <div>
                  <h3 className="text-base font-bold text-ink-primary">{activeBank.title}</h3>
                  <p className="text-xs text-ink-secondary">{activeBank.disclaimer}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={regenerating}
                    onClick={() => void handleRegenerateBank()}
                    className="inline-flex h-8 items-center gap-1 rounded-lg border border-surface-border px-3 text-xs font-medium text-ink-secondary hover:text-ink-primary"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${regenerating ? "animate-spin" : ""}`} />
                    Regenerate
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      accessToken &&
                      void downloadExamPdf(
                        accessToken,
                        `/api/v1/exam-prep/question-banks/${activeBank.id}/export/pdf`,
                        `${activeBank.title.replace(/\W+/g, "_")}.pdf`
                      )
                    }
                    className="inline-flex h-8 items-center gap-1 rounded-lg bg-brand-soft px-3 text-xs font-semibold text-brand-primary"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Export PDF
                  </button>
                </div>
              </div>

              {activeBank.questions.map((q, idx) => (
                <article key={q.id} className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="text-sm font-semibold text-ink-primary">
                      Q{idx + 1}. {q.question_text}
                    </p>
                    <div className="flex flex-wrap gap-1.5 text-[11px]">
                      <span className={`rounded-full border px-2 py-0.5 font-medium ${priorityBadge(q.priority)}`}>
                        {q.priority}
                      </span>
                      <span className="rounded-full border border-surface-border bg-surface-bg px-2 py-0.5 text-ink-secondary">
                        {q.difficulty} · {q.marks}m
                      </span>
                    </div>
                  </div>

                  {q.options && (
                    <ul className="space-y-1 rounded-xl bg-surface-bg p-3 text-xs text-ink-primary">
                      {q.options.map((opt, oi) => (
                        <li key={oi} className={q.correct_option && opt.startsWith(q.correct_option) ? "font-semibold text-emerald-700 dark:text-emerald-300" : ""}>
                          {opt}
                        </li>
                      ))}
                    </ul>
                  )}

                  {(language === "both" || language === "en") && q.answer_english && (
                    <div className="space-y-1">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">English</p>
                      <StructuredMarkdown content={q.answer_english} />
                    </div>
                  )}

                  {(language === "both" || language === "te") && q.answer_telugu && (
                    <div lang="te" className="space-y-1 border-t border-surface-border pt-3">
                      <p lang="en" className="text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">Telugu</p>
                      <StructuredMarkdown content={q.answer_telugu} />
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-surface-border pt-3 text-xs">
                    <span className="text-ink-secondary">
                      Source: {q.source_document_name}
                      {q.source_page_number ? ` · Page ${q.source_page_number}` : ""}
                      {q.source_section ? ` · ${q.source_section}` : ""}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void navigator.clipboard?.writeText(`${q.question_text}\n\n${q.answer_english || ""}\n\n${q.answer_telugu || ""}`)}
                        className="inline-flex h-7 items-center gap-1 rounded-lg border border-surface-border px-2.5 text-[11px] text-ink-secondary hover:text-ink-primary"
                      >
                        <Copy className="h-3 w-3" />
                        Copy
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleToggleBookmark(q.id, q.is_bookmarked)}
                        className={`inline-flex h-7 items-center gap-1 rounded-lg border px-2.5 text-[11px] ${q.is_bookmarked ? "border-brand-primary bg-brand-soft text-brand-primary" : "border-surface-border text-ink-secondary"}`}
                      >
                        <Bookmark className="h-3 w-3" />
                        {q.is_bookmarked ? "Saved" : "Save"}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleToggleComplete(q.id, !q.is_completed)}
                        className={`inline-flex h-7 items-center gap-1 rounded-lg border px-2.5 text-[11px] ${q.is_completed ? "border-emerald-500 bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300" : "border-surface-border text-ink-secondary"}`}
                      >
                        <CheckCircle2 className="h-3 w-3" />
                        {q.is_completed ? "Done" : "Mark Done"}
                      </button>
                    </div>
                  </div>
                </article>
              ))}
            </section>
          )}
        </div>
      )}

      {/* TAB 4: MOCK TESTS */}
      {tab === "mock" && (
        <div className="space-y-6">
          <form onSubmit={handleGenerateMockTest} className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-4">
            <h2 className="text-base font-semibold text-ink-primary">Generate Mock Examination</h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <label htmlFor="mt-mat" className="block text-xs font-medium text-ink-secondary">Material</label>
                <select id="mt-mat" value={mockMatId} onChange={(e) => { setMockMatId(e.target.value); setMockUnit("all"); }} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  <option value="">Select material…</option>
                  {readyMaterials.map((m) => <option key={m.id} value={m.id}>{m.subject_name || m.title}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="mt-unit" className="block text-xs font-medium text-ink-secondary">Unit</label>
                <select id="mt-unit" value={mockUnit} onChange={(e) => setMockUnit(e.target.value)} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  <option value="all">All Units</option>
                  {activeMockMaterial?.outline.map((u) => <option key={u.unit_number} value={String(u.unit_number)}>{u.unit_title}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="mt-diff" className="block text-xs font-medium text-ink-secondary">Difficulty</label>
                <select id="mt-diff" value={mockDifficulty} onChange={(e) => setMockDifficulty(e.target.value as "Easy" | "Medium" | "Hard")} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm">
                  <option value="Easy">Easy</option>
                  <option value="Medium">Medium</option>
                  <option value="Hard">Hard</option>
                </select>
              </div>
              <div>
                <label htmlFor="mt-count" className="block text-xs font-medium text-ink-secondary">Questions (1–15)</label>
                <input id="mt-count" type="number" min={1} max={15} value={mockCount} onChange={(e) => setMockCount(Number(e.target.value) || 5)} className="mt-1 h-9 w-full rounded-lg border border-surface-border bg-surface-bg px-2.5 text-sm" />
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {(["mcq", "2_mark", "5_mark", "10_mark", "viva"] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  aria-pressed={mockTypes.includes(t)}
                  onClick={() => toggleMockType(t)}
                  className={`rounded-lg border px-3 py-1 text-xs font-medium ${mockTypes.includes(t) ? "border-brand-primary bg-brand-soft text-brand-primary" : "border-surface-border bg-surface-bg text-ink-secondary"}`}
                >
                  {t.replace("_", " ").toUpperCase()}
                </button>
              ))}
            </div>
            <button type="submit" disabled={buildingTest || !mockMatId || mockTypes.length === 0} className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
              {buildingTest ? <Loader2 className="h-4 w-4 animate-spin" /> : <ClipboardCheck className="h-4 w-4" />}
              {buildingTest ? "Building Test…" : "Start Mock Test"}
            </button>
          </form>

          {mockError && <ErrorState title="Mock test generation failed" message={mockError} />}

          {activeTest && !attemptResult && (
            <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
                <div>
                  <h3 className="text-base font-bold text-ink-primary">{activeTest.title}</h3>
                  <p className="text-xs text-ink-secondary">{activeTest.question_count} Questions · {activeTest.total_marks} Total Marks</p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    accessToken &&
                    void downloadExamPdf(
                      accessToken,
                      `/api/v1/exam-prep/mock-tests/${activeTest.id}/export/pdf`,
                      `${activeTest.title.replace(/\W+/g, "_")}.pdf`
                    )
                  }
                  className="inline-flex h-8 items-center gap-1 rounded-lg bg-brand-soft px-3 text-xs font-semibold text-brand-primary"
                >
                  <Download className="h-3.5 w-3.5" />
                  Question Paper PDF
                </button>
              </div>
              {activeTest.questions.map((q, idx) => (
                <div key={q.id} className="space-y-2 border-b border-surface-border pb-4 last:border-b-0">
                  <p className="text-sm font-semibold text-ink-primary">Q{idx + 1}. {q.question_text} ({q.marks}m)</p>
                  {q.question_type === "mcq" && q.options ? (
                    <div className="grid gap-1.5 sm:grid-cols-2">
                      {q.options.map((opt, oi) => {
                        const letter = opt.trim().slice(0, 1).toUpperCase();
                        return (
                          <button
                            key={oi}
                            type="button"
                            onClick={() => setTestAnswers((prev) => ({ ...prev, [q.id]: letter }))}
                            className={`rounded-lg border px-3 py-2 text-left text-xs ${testAnswers[q.id] === letter ? "border-brand-primary bg-brand-soft font-semibold text-brand-primary" : "border-surface-border bg-surface-bg text-ink-primary"}`}
                          >
                            {opt}
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <textarea
                      rows={3}
                      value={testAnswers[q.id] || ""}
                      onChange={(e) => setTestAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
                      placeholder="Write your conceptual answer here…"
                      className="w-full rounded-xl border border-surface-border bg-surface-bg p-3 text-sm"
                    />
                  )}
                </div>
              ))}
              <button
                type="button"
                disabled={submittingTest}
                onClick={() => void handleSubmitMockTest()}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-6 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                {submittingTest && <Loader2 className="h-4 w-4 animate-spin" />}
                {submittingTest ? "Evaluating…" : "Submit Test"}
              </button>
            </section>
          )}

          {attemptResult && (
            <section className="space-y-4 rounded-2xl border border-emerald-200 bg-surface-card p-6 shadow-sm dark:border-emerald-900/50">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-lg font-bold text-ink-primary">
                    Score: {attemptResult.total_score} / {attemptResult.max_score} ({attemptResult.percentage}%)
                  </h3>
                  <p className="text-xs text-ink-secondary">
                    Objective: {attemptResult.objective_score} · Descriptive (AI-assisted): {attemptResult.descriptive_score}
                  </p>
                  <p className="mt-1 text-[11px] italic text-ink-secondary">{attemptResult.disclaimer}</p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    accessToken &&
                    void downloadExamPdf(
                      accessToken,
                      `/api/v1/exam-prep/attempts/${attemptResult.id}/export/pdf`,
                      `sarvaai_mock_result_${attemptResult.id.slice(0, 6)}.pdf`
                    )
                  }
                  className="inline-flex h-8 items-center gap-1 rounded-lg bg-brand-soft px-3 text-xs font-semibold text-brand-primary"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download Results PDF
                </button>
              </div>
              {attemptResult.weak_topics.length > 0 && (
                <p className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                  Weak topics to revise: <strong>{attemptResult.weak_topics.join(", ")}</strong>
                </p>
              )}
              <div className="space-y-3">
                {attemptResult.evaluations.map((ev, idx) => (
                  <div key={ev.question_id} className="rounded-xl border border-surface-border bg-surface-bg p-4 text-xs space-y-1">
                    <p className="font-semibold text-ink-primary">
                      Q{idx + 1}. {ev.question_text} — <span className={ev.is_correct ? "text-emerald-600" : "text-red-600"}>{ev.score}/{ev.max_score}</span>
                    </p>
                    <p className="text-ink-secondary">{ev.feedback}</p>
                    {ev.model_answer_english && <p className="text-ink-primary"><strong>Model (EN):</strong> {ev.model_answer_english}</p>}
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {/* TAB 5: SAVED & PROGRESS */}
      {tab === "progress" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <section className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-3">
            <h2 className="text-base font-semibold text-ink-primary">Saved Questions ({bookmarks.length})</h2>
            {bookmarks.length === 0 ? (
              <p className="text-xs text-ink-secondary">No saved questions yet. Click Save on any generated question.</p>
            ) : (
              <ul className="space-y-2.5">
                {bookmarks.map((bm) => (
                  <li key={bm.id} className="rounded-xl border border-surface-border bg-surface-bg p-3 text-xs space-y-1">
                    <div className="flex items-start justify-between gap-2">
                      <p className="font-semibold text-ink-primary">{bm.question.question_text}</p>
                      <button
                        type="button"
                        onClick={() => accessToken && void deleteBookmarkApi(accessToken, bm.id).then(() => setBookmarks((prev) => prev.filter((x) => x.id !== bm.id)))}
                        aria-label="Remove bookmark"
                        className="text-ink-secondary hover:text-red-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <p className="text-ink-secondary">
                      {bm.question.source_document_name}
                      {bm.question.source_page_number ? ` · Page ${bm.question.source_page_number}` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-3">
            <h2 className="text-base font-semibold text-ink-primary">Unit-Wise Preparation Progress</h2>
            {!progress || progress.units.length === 0 ? (
              <p className="text-xs text-ink-secondary">Generate question banks and mark questions done to track progress.</p>
            ) : (
              <ul className="space-y-3">
                {progress.units.map((u) => (
                  <li key={`${u.material_id}-${u.unit_number}`} className="rounded-xl border border-surface-border bg-surface-bg p-3 text-xs space-y-1.5">
                    <div className="flex justify-between font-semibold text-ink-primary">
                      <span>{u.material_title} {u.unit_number > 0 ? `· Unit ${u.unit_number}` : "· Overall"}</span>
                      <span>{u.completion_percent}%</span>
                    </div>
                    <div className="h-2 overflow-hidden rounded-full bg-surface-subtle">
                      <div className="h-full rounded-full bg-brand-primary" style={{ width: `${Math.min(100, u.completion_percent)}%` }} />
                    </div>
                    <p className="text-ink-secondary">
                      {u.questions_completed}/{u.questions_total} done
                      {u.attempts_count > 0 ? ` · ${u.attempts_count} mock attempt(s) · Best ${u.best_score_percent}%` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

import {
  BarChart3,
  BookOpenCheck,
  Bookmark,
  CloudSun,
  Code2,
  Eye,
  FileText,
  Globe,
  GraduationCap,
  MessageSquarePlus,
  Mic,
  Settings,
  Sparkles,
  Sprout,
  Stars,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  id: string;
  label: string;
  path: string;
  icon: LucideIcon;
  section: "workspace" | "tools" | "library";
  phase?: string;
}

export const SIDEBAR_NAV_ITEMS: NavItem[] = [
  {
    id: "dashboard",
    label: "Dashboard",
    path: "/",
    icon: Sparkles,
    section: "workspace",
  },
  {
    id: "documents",
    label: "Documents",
    path: "/documents",
    icon: FileText,
    section: "tools",
    phase: "Phase 6",
  },
  {
    id: "vision",
    label: "Vision AI",
    path: "/vision",
    icon: Eye,
    section: "tools",
    phase: "Live",
  },
  {
    id: "voice",
    label: "Voice AI",
    path: "/voice",
    icon: Mic,
    section: "tools",
    phase: "Live",
  },
  {
    id: "study",
    label: "Study Assistant",
    path: "/study",
    icon: GraduationCap,
    section: "tools",
    phase: "Phase 7",
  },
  {
    id: "exam-prep",
    label: "AI Exam Preparation",
    path: "/exam-prep",
    icon: BookOpenCheck,
    section: "tools",
    phase: "Live",
  },
  {
    id: "agriculture",
    label: "Agriculture AI",
    path: "/agriculture",
    icon: Sprout,
    section: "tools",
    phase: "Phase 11",
  },
  {
    id: "weather",
    label: "Weather",
    path: "/weather",
    icon: CloudSun,
    section: "tools",
    phase: "Phase 11",
  },
  {
    id: "analytics",
    label: "Data Analysis",
    path: "/analytics",
    icon: BarChart3,
    section: "tools",
    phase: "Live",
  },
  {
    id: "research",
    label: "Web Research",
    path: "/research",
    icon: Globe,
    section: "tools",
    phase: "Phase 8",
  },
  {
    id: "astrology",
    label: "Astrology",
    path: "/astrology",
    icon: Stars,
    section: "tools",
    phase: "Live",
  },
  {
    id: "coding",
    label: "Coding Assistant",
    path: "/coding",
    icon: Code2,
    section: "tools",
    phase: "Phase 14",
  },
  {
    id: "saved",
    label: "Saved Answers",
    path: "/saved",
    icon: Bookmark,
    section: "library",
    phase: "Phase 5",
  },
  {
    id: "settings",
    label: "Settings",
    path: "/settings",
    icon: Settings,
    section: "library",
  },
];

export interface FeatureCardItem {
  id: string;
  title: string;
  description: string;
  teluguLabel: string;
  path: string;
  icon: LucideIcon;
  phase: string;
}

export const AI_FEATURE_CARDS: FeatureCardItem[] = [
  {
    id: "ask",
    title: "Ask SarvaAI",
    description: "General questions explained clearly in simple English and Telugu.",
    teluguLabel: "ఏ ప్రశ్నకైనా సమాధానం",
    path: "/chat",
    icon: MessageSquarePlus,
    phase: "Phase 4",
  },
  {
    id: "study",
    title: "Study Assistant",
    description: "BTech & MBA 2/5/10-mark answers, MCQs, revision notes, and viva prep.",
    teluguLabel: "చదువు & పరీక్షల సహాయం",
    path: "/study",
    icon: GraduationCap,
    phase: "Phase 7",
  },
  {
    id: "exam-prep",
    title: "AI Exam Preparation",
    description: "Upload BTech PDFs for unit-wise question banks, MCQs, mock tests & revision notes.",
    teluguLabel: "పరీక్షల సిద్ధత సహాయకుడు",
    path: "/exam-prep",
    icon: BookOpenCheck,
    phase: "Live",
  },
  {
    id: "documents",
    title: "Document Assistant",
    description: "Upload PDFs, DOCX, PPTX, or notes and ask grounded RAG questions.",
    teluguLabel: "పత్రాల విశ్లేషణ",
    path: "/documents",
    icon: FileText,
    phase: "Phase 6",
  },
  {
    id: "vision",
    title: "Vision Assistant",
    description: "Upload images for OCR text extraction, descriptions, and diagram study notes.",
    teluguLabel: "చిత్రాల విశ్లేషణ",
    path: "/vision",
    icon: Eye,
    phase: "Live",
  },
  {
    id: "voice",
    title: "Voice Assistant",
    description: "Record or upload audio for bilingual transcription and AI answers.",
    teluguLabel: "వాయిస్ సహాయకుడు",
    path: "/voice",
    icon: Mic,
    phase: "Live",
  },
  {
    id: "agriculture",
    title: "Agriculture Assistant",
    description: "Crop planning, soil guidance, pest screening, and seasonal advisories.",
    teluguLabel: "వ్యవసాయ మార్గదర్శకత్వం",
    path: "/agriculture",
    icon: Sprout,
    phase: "Phase 11",
  },
  {
    id: "analytics",
    title: "Data Analyst",
    description: "Analyze CSV and Excel sheets for trends, missing values, and charts.",
    teluguLabel: "డేటా విశ్లేషణ",
    path: "/analytics",
    icon: BarChart3,
    phase: "Live",
  },
  {
    id: "weather",
    title: "Weather Assistant",
    description: "Live location-based weather forecasts and farm-ready insights.",
    teluguLabel: "వాతావరణ సమాచారం",
    path: "/weather",
    icon: CloudSun,
    phase: "Phase 11",
  },
  {
    id: "research",
    title: "Web Research",
    description: "Search current developments with real citations and source links.",
    teluguLabel: "వెబ్ పరిశోధన",
    path: "/research",
    icon: Globe,
    phase: "Phase 8",
  },
  {
    id: "astrology",
    title: "Astrology Assistant",
    description: "Traditional Rashi, Nakshatra, and Panchang information with disclaimers.",
    teluguLabel: "సాంప్రదాయ జ్యోతిష్యం",
    path: "/astrology",
    icon: Stars,
    phase: "Live",
  },
  {
    id: "coding",
    title: "Coding Assistant",
    description: "Generate, debug, explain, and safely run code in an isolated sandbox.",
    teluguLabel: "కోడింగ్ సహాయకుడు",
    path: "/coding",
    icon: Code2,
    phase: "Phase 14",
  },
];

export interface SuggestedPrompt {
  id: string;
  label: string;
  prompt: string;
  domain: string;
}

export const SUGGESTED_PROMPTS: SuggestedPrompt[] = [
  {
    id: "dbms-normalization",
    label: "DBMS Normalization",
    prompt: "Explain 1NF, 2NF, and 3NF in DBMS with simple examples in English and Telugu.",
    domain: "Study Assistant",
  },
  {
    id: "soil-crop-advice",
    label: "Kharif Crop Guide",
    prompt: "What information should I check before choosing a Kharif crop for black soil in Andhra Pradesh?",
    domain: "Agriculture AI",
  },
  {
    id: "csv-summary",
    label: "CSV Data Check",
    prompt: "How do I detect missing values, duplicates, and outliers in a sales CSV dataset?",
    domain: "Data Analysis",
  },
  {
    id: "python-debug",
    label: "Python Optimization",
    prompt: "Explain time complexity differences between list lookup and set lookup in Python.",
    domain: "Coding Assistant",
  },
];

export const ALLOWED_UPLOAD_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".txt",
  ".pptx",
  ".csv",
  ".xlsx",
  ".xls",
  ".jpg",
  ".jpeg",
  ".png",
  ".webp",
];

export const MAX_UPLOAD_SIZE_BYTES = 20 * 1024 * 1024; // 20 MB (matches backend config)

import {
  BookOpenCheck,
  Clock,
  FileText,
  LayoutDashboard,
  MessageSquareText,
  Settings,
  type LucideIcon,
} from 'lucide-react';

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  matchPrefix?: string;
}

export const NAV_ITEMS: NavItem[] = [
  { label: 'Dashboard', to: '/', icon: LayoutDashboard },
  { label: 'My Documents', to: '/documents', icon: FileText, matchPrefix: '/documents' },
  { label: 'AI Chat', to: '/chat/new', icon: MessageSquareText, matchPrefix: '/chat' },
  { label: 'Quiz Center', to: '/quizzes', icon: BookOpenCheck, matchPrefix: '/quizzes' },
  { label: 'History', to: '/history', icon: Clock, matchPrefix: '/history' },
  { label: 'Settings', to: '/settings', icon: Settings, matchPrefix: '/settings' },
];

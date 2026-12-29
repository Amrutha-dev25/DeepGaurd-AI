import type { LucideIcon } from 'lucide-react';

interface DiagnosticButtonProps {
  id: string;
  label: string;
  icon: LucideIcon;
  isActive: boolean;
  activeClass: string;
  onClick: () => void;
}

const INACTIVE_CLASS = 'bg-gray-50 dark:bg-gray-950 border-gray-200 dark:border-gray-850 hover:bg-gray-100 dark:hover:bg-gray-900 text-gray-600 dark:text-gray-400';

export default function DiagnosticButton({ id, label, icon: Icon, isActive, activeClass, onClick }: DiagnosticButtonProps) {
  return (
    <button
      onClick={onClick}
      className={`flex items-center space-x-2 px-3 py-2 rounded-xl text-left border text-xs font-medium transition ${isActive ? activeClass : INACTIVE_CLASS}`}
      id={id}
    >
      <Icon className="w-3.5 h-3.5" />
      <span>{label}</span>
    </button>
  );
}

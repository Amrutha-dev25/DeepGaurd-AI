import { AlertTriangle } from 'lucide-react';

interface AlertMessageProps {
  message: string;
}

export default function AlertMessage({ message }: AlertMessageProps) {
  return (
    <div
      role="alert"
      className="mt-3 flex items-start gap-2.5 p-3 rounded-xl bg-rose-950/20 border border-rose-900/45 text-rose-400 text-xs"
    >
      <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
      <span>{message}</span>
    </div>
  );
}

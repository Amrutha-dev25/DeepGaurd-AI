import type { ReactNode } from 'react';
import { motion } from 'motion/react';

interface PageTransitionProps {
  className: string;
  children: ReactNode;
}

/** Fades a page in and out when the active tab changes. */
export default function PageTransition({ className, children }: PageTransitionProps) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.4 }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

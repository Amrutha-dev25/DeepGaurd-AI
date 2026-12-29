import type { ReactNode } from 'react';
import { motion } from 'motion/react';

interface FadeInSectionProps {
  className: string;
  children: ReactNode;
}

/** A page section that slides in the first time it scrolls into view. */
export default function FadeInSection({ className, children }: FadeInSectionProps) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 30 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-100px' }}
      transition={{ duration: 0.8, ease: 'easeOut' }}
      className={className}
    >
      {children}
    </motion.section>
  );
}

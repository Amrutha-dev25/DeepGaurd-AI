import PageTransition from '../components/layout/PageTransition';
import HeroSection from '../features/home/HeroSection';
import NoticeSection from '../features/home/NoticeSection';
import StatsSection from '../features/home/StatsSection';
import WorkflowSection from '../features/home/WorkflowSection';
import type { TabId } from '../types/navigation';

interface HomePageProps {
  onNavigate: (tab: TabId) => void;
}

export default function HomePage({ onNavigate }: HomePageProps) {
  return (
    <PageTransition className="w-full">
      <HeroSection onNavigate={onNavigate} />
      <StatsSection />
      <NoticeSection />
      <WorkflowSection />
    </PageTransition>
  );
}

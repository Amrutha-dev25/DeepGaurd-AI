/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { useState } from 'react';
import { AnimatePresence } from 'motion/react';
import Footer from '../components/layout/Footer';
import Header from '../components/layout/Header';
import SpaceBackgroundGrid from '../components/layout/SpaceBackgroundGrid';
import { useInvestigation } from '../features/investigation/useInvestigation';
import ContactPage from '../pages/ContactPage';
import HomePage from '../pages/HomePage';
import InvestigationPage from '../pages/InvestigationPage';
import SamplesPage from '../pages/SamplesPage';
import type { TabId } from '../types/navigation';

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('home');

  // Held here, not in the page, so an analysis survives a tab change.
  const investigation = useInvestigation();

  return (
    <div className="min-h-screen bg-gray-950 text-gray-100 font-sans transition-colors duration-300 relative selection:bg-cyan-500/30 selection:text-cyan-200">

      {/* Background Matrix & Stars Canvas */}
      <div className="fixed inset-0 z-0 overflow-hidden pointer-events-none">
        <SpaceBackgroundGrid />
        <div className="absolute top-1/4 left-1/4 w-96 h-96 bg-cyan-700/5 rounded-full blur-[140px]" />
        <div className="absolute bottom-1/4 right-1/4 w-96 h-96 bg-blue-900/5 rounded-full blur-[140px]" />
      </div>

      <Header activeTab={activeTab} setActiveTab={setActiveTab} />

      <main className="relative z-10 w-full overflow-hidden">
        <AnimatePresence mode="wait">
          {activeTab === 'home' && <HomePage key="home" onNavigate={setActiveTab} />}
          {activeTab === 'samples' && <SamplesPage key="samples" />}
          {activeTab === 'test' && <InvestigationPage key="test" investigation={investigation} />}
          {activeTab === 'contact' && <ContactPage key="contact" />}
        </AnimatePresence>
      </main>

      <Footer activeTab={activeTab} setActiveTab={setActiveTab} />
    </div>
  );
}

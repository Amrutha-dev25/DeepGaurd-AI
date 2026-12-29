import PageTransition from '../components/layout/PageTransition';
import ContactForm from '../features/contact/ContactForm';
import FacilityInfo from '../features/contact/FacilityInfo';

export default function ContactPage() {
  return (
    <PageTransition className="w-full bg-gray-950 font-sans">
      <div className="py-24 md:py-32">
        <div className="max-w-[1200px] mx-auto px-5 space-y-12">
          <div className="text-center space-y-2">
            <span className="text-[10px] font-mono font-bold uppercase text-cyan-400 tracking-wider">INTAKE PORTAL</span>
            <h2 className="text-3xl md:text-4xl font-black text-white tracking-tight">
              Command Intake Portal
            </h2>
            <p className="text-xs md:text-sm text-gray-400 max-w-lg mx-auto leading-relaxed">
              Messages cannot be sent from this site yet.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-12 gap-8 items-stretch max-w-4xl mx-auto">
            <FacilityInfo />

            <div className="md:col-span-7 bg-gray-950 border border-gray-900 p-6 rounded-2xl flex flex-col justify-center min-h-[360px] shadow-md">
              <ContactForm />
            </div>
          </div>
        </div>
      </div>
    </PageTransition>
  );
}

import Hero from "../components/sections/Hero";
import Features from "../components/sections/Features";
import HowItWorks from "../components/sections/HowItWorks";
import VideoGuide from "../components/sections/VideoGuide";
import ResumeAnalysis from "../components/sections/ResumeAnalysis";
import AnalyticsPreview from "../components/sections/AnalyticsPreview";
import ForCandidates from "../components/sections/ForCandidates";
import Trust from "../components/sections/Trust";
import Faq from "../components/sections/Faq";
import Contact from "../components/sections/Contact";
import FinalCta from "../components/sections/FinalCta";
import { useDocumentMeta } from "../hooks/useDocumentMeta";
import { useSectionReveal } from "../hooks/useSectionReveal";
import { useSmoothScroll } from "../hooks/useSmoothScroll";
import { useI18n } from "../i18n";

/**
 * One story per section, in reading order: the pile becoming a shortlist, a
 * resume check to try, what companies get, how it works, the product on video,
 * analytics, both sides of one application, why to trust it (with the
 * early-access invite), questions and contact. Sections alternate
 * `section` / `section--alt` backgrounds in this order, so moving one means
 * swapping the modifier on its neighbours too.
 */
export default function LandingPage() {
  const { t } = useI18n();
  useDocumentMeta(t.meta.title, t.meta.description);
  useSectionReveal();
  useSmoothScroll();

  return (
    <>
      <Hero />
      <ResumeAnalysis />
      <Features />
      <HowItWorks />
      <VideoGuide />
      <AnalyticsPreview />
      <ForCandidates />
      <Trust />
      <Faq />
      <Contact />
      <FinalCta />
    </>
  );
}

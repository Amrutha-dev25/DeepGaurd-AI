import { jsPDF } from 'jspdf';
import type { MediaReport } from '../../types/media';
import { ASSESSMENT_NOTE, confidencePercent, VERDICT_STYLES } from '../../utils/verdictStyles';

/** Builds the PDF report and starts the download. */
export function exportReportPdf(report: MediaReport): void {
  const doc = new jsPDF({
    orientation: 'portrait',
    unit: 'mm',
    format: 'a4'
  });

  const style = VERDICT_STYLES[report.class];
  const isExample = report.isExample === true;

  // 1. Outer border
  doc.setDrawColor(15, 23, 42); // slate-900
  doc.setLineWidth(0.85);
  doc.rect(8, 8, 194, 281); // beautiful thin margin frame

  doc.setDrawColor(6, 182, 212); // cyan-500 layers
  doc.setLineWidth(0.25);
  doc.rect(9.5, 9.5, 191, 278);

  // 2. Navy header banner (RGB: 15, 23, 42)
  doc.setFillColor(15, 23, 42);
  doc.rect(10, 10, 190, 24, "F");

  // Cyan Accent line inside header bottom
  doc.setFillColor(6, 182, 212);
  doc.rect(10, 33, 190, 1, "F");

  // Header Title Texts
  doc.setFont("helvetica", "bold");
  doc.setFontSize(16);
  doc.setTextColor(255, 255, 255);
  doc.text("DEEPFAKE FORENSICS INTELLIGENCE LAB", 16, 19);

  doc.setFont("helvetica", "normal");
  doc.setFontSize(9);
  doc.setTextColor(6, 182, 212); // cyan
  doc.text("AUTOMATED MEDIA ANALYSIS REPORT", 16, 25);

  doc.setFont("courier", "bold");
  doc.setFontSize(8);
  doc.setTextColor(200, 200, 200);
  doc.text(`REPORT ID: ${report.id}`, 16, 30);

  // 3. Verdict Highlight Box (depending on class)
  // Verdict banner box
  doc.setFillColor(...style.rgb);
  doc.rect(14, 38, 182, 14, "F");

  doc.setFont("helvetica", "bold");
  doc.setFontSize(11);
  doc.setTextColor(255, 255, 255);
  doc.text(isExample ? `INVENTED EXAMPLE, NOT A DETECTION: ${style.cardLabel}` : `AUTOMATED RESULT: ${style.pdfLabel}`, 20, 47);

  // 4. Case Metadata Grid
  let currentY = 58;

  const drawSectionHeader = (title: string) => {
    doc.setFillColor(241, 245, 249); // light-slate grayish
    doc.rect(14, currentY, 182, 7, "F");
    doc.setFont("helvetica", "bold");
    doc.setFontSize(9);
    doc.setTextColor(15, 23, 42); // slate-900
    doc.text(title, 18, currentY + 5);
    currentY += 12;
  };

  // Draw Meta Values
  doc.setFont("helvetica", "bold");
  doc.setFontSize(9);
  doc.setTextColor(100, 116, 139); // cool gray

  // Left column labels
  doc.text("FILE NAME / TARGET ID:", 16, 58);
  doc.text("TARGET FORMAT TYPE:", 16, 64);
  doc.text("EVIDENCE CATEGORY:", 16, 70);

  // Right column labels
  doc.text("REPORT CREATED:", 112, 58);
  doc.text("CONFIDENCE:", 112, 64);
  doc.text("THREAT SEVERITY:", 112, 70);

  // Fill values
  doc.setFont("helvetica", "bold");
  doc.setTextColor(15, 23, 42);
  // Clean Title wrap
  const titleStr = report.title.length > 35 ? report.title.substring(0, 32) + "..." : report.title;
  doc.text(titleStr, 62, 58);
  doc.text(report.type.toUpperCase(), 62, 64);
  doc.text(report.category.toUpperCase(), 62, 70);

  // Right column values
  const timeStr = new Date().toLocaleString();
  doc.text(timeStr, 156, 58);

  // Color code model confidence and threat
  doc.setTextColor(...style.rgb);
  doc.text(`${confidencePercent(report)}% ${isExample ? '(invented)' : 'Confidence Score'}`, 156, 64);
  doc.text(`${report.risk.toUpperCase()} LEVEL`, 156, 70);

  // Reset text color to slate
  doc.setTextColor(15, 23, 42);

  // Update Y position after grid
  currentY = 78;

  // 5. Section I: Findings
  drawSectionHeader("I. FINDINGS");

  doc.setFont("helvetica", "normal");
  doc.setFontSize(9.5);

  report.findings.forEach((finding, idx) => {
    // Drawing a tiny square bullet matching verdict color
    doc.setFillColor(...style.rgb);
    doc.rect(17, currentY - 2.5, 1.8, 1.8, "F");

    doc.setFont("helvetica", "bold");
    doc.setTextColor(15, 23, 42);
    doc.text(`[Finding ${idx + 1}]:`, 21, currentY - 1);

    doc.setFont("helvetica", "normal");
    doc.setTextColor(51, 65, 85); // slate-700
    // Wrap finding description text nicely
    const textX = 64;
    const maxTextW = 126;
    const lines = doc.splitTextToSize(finding, maxTextW);
    doc.text(lines, textX, currentY - 1);
    currentY += (lines.length * 4.5) + 3.5;
  });

  currentY += 3;

  // 6. Section II: Summary
  drawSectionHeader("II. SUMMARY");

  doc.setFont("helvetica", "normal");
  doc.setFontSize(9);
  doc.setTextColor(51, 65, 85);
  const explanationLines = doc.splitTextToSize(report.explanation, 178);
  doc.text(explanationLines, 16, currentY);
  currentY += (explanationLines.length * 4.5) + 8;

  // 7. Section III: Recommendations
  drawSectionHeader("III. RECOMMENDATIONS");

  doc.setFont("helvetica", "normal");
  doc.setFontSize(9);
  doc.setTextColor(51, 65, 85);
  const circulationLines = doc.splitTextToSize(report.checkCirculating, 178);
  doc.text(circulationLines, 16, currentY);
  currentY += (circulationLines.length * 4.5) + 12;

  // 8. File hash and limits
  // Draw separator
  doc.setDrawColor(226, 232, 240); // slate-200
  doc.setLineWidth(0.4);
  doc.line(14, currentY, 196, currentY);
  currentY += 8;

  // The hash identifies the file. It does not encrypt or authenticate anything.
  doc.setFont("courier", "bold");
  doc.setFontSize(7.5);
  doc.setTextColor(148, 163, 184); // slate-400
  doc.text("SHA-256 HASH OF THE ANALYSED FILE", 16, currentY);
  doc.text(report.sha256 || (isExample ? 'None: no file was analysed.' : 'Not available.'), 16, currentY + 3.5);

  doc.setFont("helvetica", "bold");
  doc.setFontSize(8.5);
  doc.setTextColor(6, 182, 212); // cyan accent
  doc.text(isExample ? "[ ILLUSTRATIVE EXAMPLE, NOT EVIDENCE ]" : "[ AUTOMATED RESULT, NOT CERTIFIED EVIDENCE ]", 110, currentY);

  doc.setFont("helvetica", "normal");
  doc.setFontSize(7.5);
  doc.setTextColor(100, 116, 139);
  doc.text(ASSESSMENT_NOTE, 16, currentY + 9);
  doc.text("The hash identifies the file; it does not show whether the content is authentic.", 16, currentY + 13);

  // Save PDF file
  doc.save(`${isExample ? 'Example' : 'Forensics'}-Report-${report.id}-${report.class}.pdf`);
}

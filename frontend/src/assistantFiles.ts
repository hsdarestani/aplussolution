import { Capacitor } from '@capacitor/core';
import { Directory, Filesystem } from '@capacitor/filesystem';
import { FileViewer } from '@capacitor/file-viewer';
import { Share } from '@capacitor/share';
import { openPdfDocument } from './openPdfDocument';
import { saveSchedulePdf } from './saveSchedulePdf';

export async function deliverAssistantFile(blob: Blob, filename: string, action: 'download' | 'open' | 'share') {
  if (Capacitor.isNativePlatform()) {
    if (filename.endsWith('.pdf') && action === 'open') return openPdfDocument(blob, filename);
    if (filename.endsWith('.pdf') && action === 'download') return saveSchedulePdf(blob, filename);
    const data = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error('Datei konnte nicht gelesen werden.'));
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.readAsDataURL(blob);
    });
    const file = await Filesystem.writeFile({
      path: `KI-Berichte/${crypto.randomUUID()}/${filename}`,
      directory: action === 'download' ? Directory.Documents : Directory.Cache,
      recursive: true,
      data,
    });
    if (action === 'share') await Share.share({ files: [file.uri], title: filename });
    if (action === 'open') await FileViewer.openDocumentFromLocalPath({ path: file.uri });
    return;
  }
  if (action === 'share' && navigator.share) {
    const files = [new File([blob], filename, { type: blob.type })];
    if (navigator.canShare?.({ files })) {
      await navigator.share({ files, title: filename });
      return;
    }
    throw new Error('Dieser Browser unterstützt das Teilen von Dateien nicht. Bitte herunterladen.');
  }
  if (action === 'share') throw new Error('Dieser Browser unterstützt das Teilen von Dateien nicht. Bitte herunterladen.');
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  if (action === 'download') anchor.download = filename;
  else { anchor.target = '_blank'; anchor.rel = 'noopener'; }
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// Скачивание и шаринг файлов документов (docx/pdf).
// Используется legacy API expo-file-system (SDK 58): downloadAsync + documentDirectory.
import * as FileSystem from 'expo-file-system/legacy';
import * as Sharing from 'expo-sharing';
import { documentDownloadUrl } from './api';
import { getAuthToken } from './api';

export async function downloadDocument(
  documentId: string,
  format: 'docx' | 'pdf',
  fileName: string,
): Promise<string> {
  const url = documentDownloadUrl(documentId, format);
  const token = getAuthToken();
  const target = `${FileSystem.documentDirectory}${fileName}`;
  const result = await FileSystem.downloadAsync(url, target, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (result.status !== 200) {
    throw new Error('Не удалось скачать файл. Попробуйте снова.');
  }
  return result.uri;
}

export async function shareFile(uri: string): Promise<void> {
  const available = await Sharing.isAvailableAsync();
  if (!available) {
    throw new Error('На этом устройстве нет функции отправки файлов.');
  }
  await Sharing.shareAsync(uri);
}

/** Скачать документ и сразу открыть системный шаринг (отправить/сохранить). */
export async function downloadAndShare(
  documentId: string,
  format: 'docx' | 'pdf',
  fileName: string,
): Promise<string> {
  const uri = await downloadDocument(documentId, format, fileName);
  await shareFile(uri);
  return uri;
}

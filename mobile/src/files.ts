// Скачивание и шаринг файлов документов (docx/pdf) и архива данных.
// Используется legacy API expo-file-system (SDK 58): downloadAsync + documentDirectory.
// Скачивание документов — ТОЛЬКО по подписанной ссылке
// (POST /documents/{id}/download-link): прямой /download без подписи
// всегда даёт 403.
import * as FileSystem from 'expo-file-system/legacy';
import * as Sharing from 'expo-sharing';
import { getAuthToken, getDownloadUrl } from './api';

export async function downloadDocument(
  documentId: string,
  format: 'docx' | 'pdf',
  fileName: string,
): Promise<string> {
  const url = await getDownloadUrl(documentId, format);
  const target = `${FileSystem.documentDirectory}${fileName}`;
  // /download требует И подпись в URL, И авторизацию (get_current_user):
  // в вебе cookie уходит сам с переходом по ссылке, а downloadAsync
  // ничего не шлёт — без заголовка будет 401.
  const token = getAuthToken();
  const result = await FileSystem.downloadAsync(
    url,
    target,
    token ? { headers: { Authorization: `Bearer ${token}` } } : undefined,
  );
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

/** Скачать архив своих данных (POST /api/export отдаёт ZIP).
 * downloadAsync не умеет POST, поэтому скачиваем через fetch и пишем
 * base64 в файл. */
export async function downloadExportArchive(fileName: string): Promise<string> {
  const { API_URL } = await import('./api');
  const token = getAuthToken();
  const res = await fetch(`${API_URL}/api/export`, {
    method: 'POST',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    throw new Error(`Не удалось запросить архив (ошибка ${res.status}). Попробуйте снова.`);
  }
  const blob = await res.blob();
  const base64 = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const dataUrl = String(reader.result || '');
      resolve(dataUrl.split(',')[1] || '');
    };
    reader.onerror = () => reject(new Error('Не удалось прочитать архив.'));
    reader.readAsDataURL(blob);
  });
  const target = `${FileSystem.documentDirectory}${fileName}`;
  await FileSystem.writeAsStringAsync(target, base64, {
    encoding: FileSystem.EncodingType.Base64,
  });
  return target;
}

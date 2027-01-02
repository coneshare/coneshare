import { describe, it, expect } from 'vitest';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from '../locales/en/translation.json';
import zhHans from '../locales/zh-hans/translation.json';
import ru from '../locales/ru/translation.json';
import de from '../locales/de/translation.json';
import fr from '../locales/fr/translation.json';
import nl from '../locales/nl/translation.json';
import { formatDate, formatRelativeTime } from '../utils/formatters';
import { getLocalizedErrorMessage } from '../utils/errorTranslator';
import appI18n from '../i18n';

function createTestI18n() {
  const instance = i18n.createInstance();
  instance.use(initReactI18next).init({
    resources: {
      en: { translation: en },
      'zh-hans': { translation: zhHans },
      zh: { translation: zhHans },
      ru: { translation: ru },
      de: { translation: de },
      fr: { translation: fr },
      nl: { translation: nl },
    },
    fallbackLng: 'en',
    load: 'currentOnly',
    lowerCaseLng: true,
    supportedLngs: ['en', 'zh-hans', 'zh', 'ru', 'de', 'fr', 'nl'],
    interpolation: { escapeValue: false },
  });
  return instance;
}

describe('Frontend i18n System', () => {
  it('loads English translations by default', () => {
    const testI18n = createTestI18n();
    expect(testI18n.t('common.save')).toBe('Save Changes');
    expect(testI18n.t('common.edit')).toBe('Edit');
    expect(testI18n.t('viewer.preview')).toBe('Preview');
    expect(testI18n.t('nav.dashboard')).toBe('Dashboard');
    expect(testI18n.t('dashboard.title')).toBe('Dashboard');
    expect(testI18n.t('dashboard.dailyVisits')).toBe('Daily Visits (Last 30 Days)');
    expect(testI18n.t('analytics.visitor')).toBe('Visitor');
    expect(testI18n.t('documents.newFolderTitle')).toBe('Create New Folder');
    expect(testI18n.t('documents.moveTitle')).toBe('Move Items');
    expect(testI18n.t('documents.emptyStateNotice')).toBe('Drag and drop files or folders here, or use the upload button to get started.');
    expect(testI18n.t('datarooms.deleteSuccess', { name: 'Alpha' })).toBe('Dataroom "Alpha" deleted successfully.');
    expect(testI18n.t('links.deleteSuccess', { name: 'Link A' })).toBe('Link "Link A" deleted successfully.');
    expect(testI18n.t('nav.adminPanel')).toBe('Admin Panel');
    expect(testI18n.t('settings.title')).toBe('User Settings');
    expect(testI18n.t('admin.resetPassword')).toBe('Reset Password');
    expect(testI18n.t('admin.resetUserPasswordDesc')).toBe('All existing active sessions for this user will be revoked immediately.');
  });

  it('switches language to Simplified Chinese (zh-hans)', async () => {
    const testI18n = createTestI18n();
    await testI18n.changeLanguage('zh-hans');
    expect(testI18n.t('common.save')).toBe('保存修改');
    expect(testI18n.t('common.edit')).toBe('编辑');
    expect(testI18n.t('viewer.preview')).toBe('预览');
    expect(testI18n.t('nav.dashboard')).toBe('仪表盘');
    expect(testI18n.t('dashboard.title')).toBe('仪表盘');
    expect(testI18n.t('dashboard.dailyVisits')).toBe('每日访问量（近30天）');
    expect(testI18n.t('analytics.visitor')).toBe('访客');
    expect(testI18n.t('documents.newFolderTitle')).toBe('新建文件夹');
    expect(testI18n.t('documents.renameTitle')).toBe('重命名项目');
    expect(testI18n.t('documents.moveTitle')).toBe('移动项目');
    expect(testI18n.t('documents.emptyStateNotice')).toBe('将文件或文件夹拖放到此处，或使用上传按钮开始。');
    expect(testI18n.t('datarooms.deleteSuccess', { name: 'Alpha' })).toBe('数据室“Alpha”删除成功。');
    expect(testI18n.t('links.deleteSuccess', { name: 'Link A' })).toBe('链接“Link A”删除成功。');
    expect(testI18n.t('nav.adminPanel')).toBe('管理后台');
    expect(testI18n.t('settings.title')).toBe('用户设置');
    expect(testI18n.t('admin.resetPassword')).toBe('重置密码');
    expect(testI18n.t('admin.resetUserPasswordDesc')).toBe('该用户的所有当前活跃会话将立即撤销。');
    expect(testI18n.t('datarooms.enableQnaHelp')).toBe('允许访问者在此数据室内提问。关闭此项将禁用该数据室所有链接中的问答功能。');
    expect(testI18n.t('datarooms.displayOrderUpdated')).toBe('显示顺序已更新。');
  });

  it('switches language to Russian (ru)', async () => {
    const testI18n = createTestI18n();
    await testI18n.changeLanguage('ru');
    expect(testI18n.t('common.save')).toBe('Сохранить изменения');
    expect(testI18n.t('common.edit')).toBe('Редактировать');
    expect(testI18n.t('viewer.preview')).toBe('Предпросмотр');
    expect(testI18n.t('nav.dashboard')).toBe('Панель управления');
    expect(testI18n.t('dashboard.title')).toBe('Панель управления');
    expect(testI18n.t('dashboard.dailyVisits')).toBe('Ежедневные посещения (последние 30 дней)');
    expect(testI18n.t('analytics.visitor')).toBe('Посетитель');
    expect(testI18n.t('documents.newFolderTitle')).toBe('Создать новую папку');
    expect(testI18n.t('documents.renameTitle')).toBe('Переименовать объект');
    expect(testI18n.t('documents.moveTitle')).toBe('Переместить элементы');
    expect(testI18n.t('settings.title')).toBe('Настройки пользователя');
    expect(testI18n.t('admin.resetPassword')).toBe('Сбросить пароль');
    expect(testI18n.t('admin.resetUserPasswordDesc')).toBe('Все активные сессии этого пользователя будут немедленно аннулированы.');
  });

  it('switches language to German (de)', async () => {
    const testI18n = createTestI18n();
    await testI18n.changeLanguage('de');
    expect(testI18n.t('common.save')).toBe('Änderungen speichern');
    expect(testI18n.t('common.edit')).toBe('Bearbeiten');
    expect(testI18n.t('viewer.preview')).toBe('Vorschau');
    expect(testI18n.t('nav.dashboard')).toBe('Dashboard');
    expect(testI18n.t('dashboard.title')).toBe('Dashboard');
    expect(testI18n.t('dashboard.dailyVisits')).toBe('Tägliche Besuche (letzte 30 Tage)');
    expect(testI18n.t('analytics.visitor')).toBe('Besucher');
    expect(testI18n.t('documents.newFolderTitle')).toBe('Neuen Ordner erstellen');
    expect(testI18n.t('documents.renameTitle')).toBe('Element umbenennen');
    expect(testI18n.t('documents.moveTitle')).toBe('Elemente verschieben');
    expect(testI18n.t('settings.title')).toBe('Benutzereinstellungen');
    expect(testI18n.t('admin.resetPassword')).toBe('Passwort zurücksetzen');
    expect(testI18n.t('admin.resetUserPasswordDesc')).toBe('Alle bestehenden aktiven Sitzungen für diesen Benutzer werden sofort widerrufen.');
  });

  it('switches language to French (fr)', async () => {
    const testI18n = createTestI18n();
    await testI18n.changeLanguage('fr');
    expect(testI18n.t('common.save')).toBe('Enregistrer les modifications');
    expect(testI18n.t('common.edit')).toBe('Modifier');
    expect(testI18n.t('viewer.preview')).toBe('Aperçu');
    expect(testI18n.t('nav.dashboard')).toBe('Tableau de bord');
    expect(testI18n.t('dashboard.title')).toBe('Tableau de bord');
    expect(testI18n.t('dashboard.dailyVisits')).toBe('Visites quotidiennes (30 derniers jours)');
    expect(testI18n.t('analytics.visitor')).toBe('Visiteur');
    expect(testI18n.t('documents.newFolderTitle')).toBe('Créer un nouveau dossier');
    expect(testI18n.t('documents.renameTitle')).toBe("Renommer l'élément");
    expect(testI18n.t('documents.moveTitle')).toBe('Déplacer les éléments');
    expect(testI18n.t('settings.title')).toBe('Paramètres utilisateur');
    expect(testI18n.t('admin.resetPassword')).toBe('Réinitialiser le mot de passe');
    expect(testI18n.t('admin.resetUserPasswordDesc')).toBe('Toutes les sessions actives existantes de cet utilisateur seront immédiatement révoquées.');
  });

  it('switches language to Dutch (nl)', async () => {
    const testI18n = createTestI18n();
    await testI18n.changeLanguage('nl');
    expect(testI18n.t('common.save')).toBe('Wijzigingen opslaan');
    expect(testI18n.t('common.edit')).toBe('Bewerken');
    expect(testI18n.t('viewer.preview')).toBe('Voorbeeld');
    expect(testI18n.t('nav.dashboard')).toBe('Dashboard');
    expect(testI18n.t('nav.trash')).toBe('Prullenbak');
    expect(testI18n.t('dashboard.dailyVisits')).toBe('Dagelijkse bezoeken (laatste 30 dagen)');
    expect(testI18n.t('analytics.visitor')).toBe('Bezoeker');
    expect(testI18n.t('documents.newFolderTitle')).toBe('Nieuwe map aanmaken');
    expect(testI18n.t('documents.moveTitle')).toBe('Items verplaatsen');
    expect(testI18n.t('settings.title')).toBe('Gebruikersinstellingen');
    expect(testI18n.t('admin.resetPassword')).toBe('Wachtwoord resetten');
    expect(testI18n.t('documents.folderCreatedSuccess', { name: 'Projects' })).toBe('Map "Projects" is aangemaakt.');
    expect(testI18n.t('documents.uploadedBy', { name: 'Alice', email: 'alice@example.com' })).toBe('Geüpload door Alice (alice@example.com)');
    expect(testI18n.t('cloudImport.title', { provider: 'Dropbox' })).toBe('Importeren uit Dropbox');
    expect(testI18n.t('errors.linkRequiresEmail')).toBe('Voor deze link is een e-mailadres vereist om te bekijken.');
  });

  const flattenKeys = (obj, prefix = '') => Object.entries(obj).flatMap(([k, v]) =>
    (v && typeof v === 'object' ? flattenKeys(v, `${prefix}${k}.`) : [[`${prefix}${k}`, v]]));
  const extractPlaceholders = (str) => (String(str).match(/{{[^}]+}}/g) || []).sort();

  const supportedLocaleBundles = [
    { code: 'zh-hans', bundle: zhHans, name: 'Simplified Chinese' },
    { code: 'ru', bundle: ru, name: 'Russian' },
    { code: 'de', bundle: de, name: 'German' },
    { code: 'fr', bundle: fr, name: 'French' },
    { code: 'nl', bundle: nl, name: 'Dutch' },
  ];

  supportedLocaleBundles.forEach(({ code, bundle, name }) => {
    it(`covers all English keys and placeholder signatures for ${name} (${code})`, () => {
      const enEntries = Object.fromEntries(flattenKeys(en));
      const targetEntries = Object.fromEntries(flattenKeys(bundle));
      const enKeys = Object.keys(enEntries);
      const targetKeySet = new Set(Object.keys(targetEntries));

      const missingKeys = enKeys.filter((k) => !targetKeySet.has(k));
      expect(missingKeys, `Missing keys in ${code}`).toEqual([]);

      for (const key of enKeys) {
        expect(extractPlaceholders(targetEntries[key]), `Placeholder mismatch in ${code}.${key}`).toEqual(extractPlaceholders(enEntries[key]));
      }
    });
  });

  it('has exact 1:1 key parity with English for Dutch (nl)', () => {
    const enEntries = Object.fromEntries(flattenKeys(en));
    const nlEntries = Object.fromEntries(flattenKeys(nl));
    expect(Object.keys(nlEntries).sort()).toEqual(Object.keys(enEntries).sort());
  });

  it('falls back to English for missing keys in non-English locale', async () => {
    const testI18n = createTestI18n();
    await testI18n.changeLanguage('zh-hans');
    expect(testI18n.t('nonexistent.key.name')).toBe('nonexistent.key.name');
  });

  it('correctly formats v4 plurals across languages', async () => {
    const testI18n = createTestI18n();

    // English plurals (_one / _other)
    await testI18n.changeLanguage('en');
    expect(testI18n.t('links.settingCount', { count: 1 })).toBe('1 Setting');
    expect(testI18n.t('links.settingCount', { count: 5 })).toBe('5 Settings');
    expect(testI18n.t('documents.itemCount', { count: 1 })).toBe('1 item');
    expect(testI18n.t('documents.itemCount', { count: 3 })).toBe('3 items');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 1 })).toBe('Add 1 item');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 4 })).toBe('Add 4 items');
    expect(testI18n.t('trash.itemsSelected', { count: 1 })).toBe('1 item selected');
    expect(testI18n.t('trash.itemsSelected', { count: 2 })).toBe('2 items selected');

    // French plurals (_one / _other)
    await testI18n.changeLanguage('fr');
    expect(testI18n.t('links.settingCount', { count: 1 })).toBe('1 paramètre');
    expect(testI18n.t('links.settingCount', { count: 5 })).toBe('5 paramètres');
    expect(testI18n.t('documents.itemCount', { count: 1 })).toBe('1 élément');
    expect(testI18n.t('documents.itemCount', { count: 3 })).toBe('3 éléments');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 1 })).toBe('Ajouter 1 élément');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 4 })).toBe('Ajouter 4 éléments');
    expect(testI18n.t('trash.itemsSelected', { count: 1 })).toBe('1 élément sélectionné');
    expect(testI18n.t('trash.itemsSelected', { count: 2 })).toBe('2 éléments sélectionnés');
    expect(testI18n.t('qna.threadsCount', { count: 1 })).toBe('1 fil');
    expect(testI18n.t('qna.threadsCount', { count: 5 })).toBe('5 fils');
    expect(testI18n.t('qna.threadsCount', { count: 1000000 })).toBe('1000000 fils');

    // Dutch plurals (_one / _other)
    await testI18n.changeLanguage('nl');
    expect(testI18n.t('links.settingCount', { count: 1 })).toBe('1 instelling');
    expect(testI18n.t('links.settingCount', { count: 5 })).toBe('5 instellingen');
    expect(testI18n.t('documents.itemCount', { count: 1 })).toBe('1 item');
    expect(testI18n.t('documents.itemCount', { count: 3 })).toBe('3 items');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 1 })).toBe('1 item toevoegen');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 4 })).toBe('4 items toevoegen');
    expect(testI18n.t('trash.itemsSelected', { count: 1 })).toBe('1 item geselecteerd');
    expect(testI18n.t('trash.itemsSelected', { count: 2 })).toBe('2 items geselecteerd');

    // German plurals (_one / _other)
    await testI18n.changeLanguage('de');
    expect(testI18n.t('links.settingCount', { count: 1 })).toBe('1 Einstellung');
    expect(testI18n.t('links.settingCount', { count: 5 })).toBe('5 Einstellungen');
    expect(testI18n.t('documents.itemCount', { count: 1 })).toBe('1 Element');
    expect(testI18n.t('documents.itemCount', { count: 3 })).toBe('3 Elemente');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 1 })).toBe('1 Element hinzufügen');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 4 })).toBe('4 Elemente hinzufügen');
    expect(testI18n.t('trash.itemsSelected', { count: 1 })).toBe('1 Element ausgewählt');
    expect(testI18n.t('trash.itemsSelected', { count: 2 })).toBe('2 Elemente ausgewählt');

    // Chinese plurals (_other)
    await testI18n.changeLanguage('zh-hans');
    expect(testI18n.t('links.settingCount', { count: 1 })).toBe('1 项设置');
    expect(testI18n.t('links.settingCount', { count: 5 })).toBe('5 项设置');
    expect(testI18n.t('documents.itemCount', { count: 1 })).toBe('1 个项目');
    expect(testI18n.t('documents.itemCount', { count: 3 })).toBe('3 个项目');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 1 })).toBe('添加 1 个项目');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 4 })).toBe('添加 4 个项目');
    expect(testI18n.t('trash.itemsSelected', { count: 1 })).toBe('已选择 1 个项目');
    expect(testI18n.t('trash.itemsSelected', { count: 2 })).toBe('已选择 2 个项目');

    // Russian plurals (_one / _few / _many)
    await testI18n.changeLanguage('ru');
    expect(testI18n.t('links.settingCount', { count: 1 })).toBe('1 настройка');
    expect(testI18n.t('links.settingCount', { count: 3 })).toBe('3 настройки');
    expect(testI18n.t('links.settingCount', { count: 5 })).toBe('5 настроек');
    expect(testI18n.t('documents.itemCount', { count: 1 })).toBe('1 элемент');
    expect(testI18n.t('documents.itemCount', { count: 2 })).toBe('2 элемента');
    expect(testI18n.t('documents.itemCount', { count: 5 })).toBe('5 элементов');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 1 })).toBe('Добавить 1 элемент');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 3 })).toBe('Добавить 3 элемента');
    expect(testI18n.t('datarooms.addSelectedItems', { count: 10 })).toBe('Добавить 10 элементов');
    expect(testI18n.t('trash.itemsSelected', { count: 1 })).toBe('Выбран 1 элемент');
    expect(testI18n.t('trash.itemsSelected', { count: 4 })).toBe('Выбрано 4 элемента');
    expect(testI18n.t('trash.itemsSelected', { count: 6 })).toBe('Выбрано 6 элементов');
    expect(testI18n.t('datarooms.pendingChanges', { count: 1 })).toBe('1 несохранённое изменение');
    expect(testI18n.t('datarooms.pendingChanges', { count: 2 })).toBe('2 несохранённых изменения');
    expect(testI18n.t('datarooms.pendingChanges', { count: 5 })).toBe('5 несохранённых изменений');
  });

  it('translates folder creation and upload progress indicator strings correctly across locales', async () => {
    const testI18n = createTestI18n();

    // English
    await testI18n.changeLanguage('en');
    expect(testI18n.t('documents.folderCreatedSuccess', { name: 'Projects' })).toBe('Folder "Projects" created successfully.');
    expect(testI18n.t('documents.requestFiles')).toBe('Request Files');
    expect(testI18n.t('documents.copy')).toBe('Copy');
    expect(testI18n.t('documents.copyingItem', { name: 'Doc.pdf' })).toBe('Copying "Doc.pdf"...');
    expect(testI18n.t('documents.copySuccess', { name: 'Doc.pdf' })).toBe('"Doc.pdf" was copied successfully.');
    expect(testI18n.t('documents.deleteConfirmTitleName', { name: 'Report.pdf' })).toBe('Move "Report.pdf" to Trash?');
    expect(testI18n.t('documents.moveToTrash')).toBe('Move to Trash');
    expect(testI18n.t('documents.deleteItemSuccess', { name: 'Report.pdf' })).toBe('"Report.pdf" deleted successfully.');
    expect(testI18n.t('documents.uploadedBy', { name: 'Alice', email: 'alice@example.com' })).toBe('Uploaded by Alice (alice@example.com)');
    expect(testI18n.t('documents.me')).toBe('Me');
    expect(testI18n.t('cloudImport.title', { provider: 'Dropbox' })).toBe('Import from Dropbox');
    expect(testI18n.t('cloudImport.import')).toBe('Import');
    expect(testI18n.t('links.statusToggleSuccess', { name: 'Public Link', status: testI18n.t('links.activeStatus') })).toBe('Link "Public Link" is now active.');
    expect(testI18n.t('links.copiedToClipboard')).toBe('Link copied to clipboard!');
    expect(testI18n.t('fileRequests.copyLinkSuccess')).toBe('Link copied to clipboard!');
    expect(testI18n.t('errors.linkRequiresEmail')).toBe('This link requires an email address to view.');
    expect(testI18n.t('errors.linkPasswordProtected')).toBe('This link is password-protected. Please enter the password to continue.');
    expect(testI18n.t('viewer.previousPage')).toBe('Previous page');
    expect(testI18n.t('viewer.toggleFullscreen')).toBe('Toggle fullscreen');
    expect(testI18n.t('viewer.view')).toBe('View');
    expect(testI18n.t('viewer.download')).toBe('Download');
    expect(testI18n.t('viewer.prevFile')).toBe('Prev File');
    expect(testI18n.t('viewer.nextFileLabel')).toBe('Next File');
    expect(testI18n.t('viewer.collapseSidebar')).toBe('Collapse Sidebar');
    expect(testI18n.t('viewer.previewUnavailable')).toBe('Preview unavailable');
    expect(testI18n.t('viewer.previewNotAvailableNotice')).toBe('This type of file is not available for online preview. Download the file and open it on your device.');
    expect(testI18n.t('errors.documentTooManyPages')).toBe('Document has too many pages to generate a preview.');
    expect(testI18n.t('qna.title')).toBe('Q&A');
    expect(testI18n.t('qna.documentQna')).toBe('Document Q&A');
    expect(testI18n.t('qna.openDocumentQna')).toBe('Open Q&A for this document');
    expect(testI18n.t('qna.askPlaceholder')).toBe('Ask a question');
    expect(testI18n.t('qna.questionSent')).toBe('Question sent.');
    expect(testI18n.t('uploads.uploading', { count: 2 })).toBe('Uploading 2 files...');
    expect(testI18n.t('uploads.allComplete')).toBe('All uploads complete!');
    expect(testI18n.t('uploads.failedCount', { count: 1 })).toBe('1 upload failed.');
    expect(testI18n.t('uploads.overallProgress')).toBe('Overall Progress');

    // Chinese (Simplified)
    await testI18n.changeLanguage('zh-hans');
    expect(testI18n.t('documents.folderCreatedSuccess', { name: 'Projects' })).toBe('文件夹 "Projects" 创建成功。');
    expect(testI18n.t('documents.requestFiles')).toBe('收集文件');
    expect(testI18n.t('documents.copy')).toBe('复制');
    expect(testI18n.t('documents.copyingItem', { name: 'Doc.pdf' })).toBe('正在复制“Doc.pdf”...');
    expect(testI18n.t('documents.copySuccess', { name: 'Doc.pdf' })).toBe('“Doc.pdf”已成功复制。');
    expect(testI18n.t('documents.deleteConfirmTitleName', { name: 'Report.pdf' })).toBe('将“Report.pdf”移动到回收站？');
    expect(testI18n.t('documents.moveToTrash')).toBe('移动到回收站');
    expect(testI18n.t('documents.deleteItemSuccess', { name: 'Report.pdf' })).toBe('“Report.pdf”已成功删除。');
    expect(testI18n.t('documents.uploadedBy', { name: 'Alice', email: 'alice@example.com' })).toBe('由 Alice (alice@example.com) 上传');
    expect(testI18n.t('documents.me')).toBe('我');
    expect(testI18n.t('cloudImport.title', { provider: 'Dropbox' })).toBe('从 Dropbox 导入');
    expect(testI18n.t('cloudImport.import')).toBe('导入');
    expect(testI18n.t('links.statusToggleSuccess', { name: 'Public Link', status: testI18n.t('links.activeStatus') })).toBe('链接“Public Link”现已启用。');
    expect(testI18n.t('links.copiedToClipboard')).toBe('链接已复制到剪贴板！');
    expect(testI18n.t('fileRequests.copyLinkSuccess')).toBe('链接已复制到剪贴板！');
    expect(testI18n.t('errors.linkRequiresEmail')).toBe('此链接需要输入邮箱地址才能查看。');
    expect(testI18n.t('errors.linkPasswordProtected')).toBe('此链接受密码保护。请输入密码继续。');
    expect(testI18n.t('viewer.previousPage')).toBe('上一页');
    expect(testI18n.t('viewer.toggleFullscreen')).toBe('切换全屏');
    expect(testI18n.t('viewer.view')).toBe('查看');
    expect(testI18n.t('viewer.download')).toBe('下载');
    expect(testI18n.t('viewer.prevFile')).toBe('上一个文件');
    expect(testI18n.t('viewer.nextFileLabel')).toBe('下一个文件');
    expect(testI18n.t('viewer.collapseSidebar')).toBe('折叠侧边栏');
    expect(testI18n.t('viewer.previewUnavailable')).toBe('预览不可用');
    expect(testI18n.t('viewer.previewNotAvailableNotice')).toBe('此文件类型不支持在线预览。请下载文件并在您的设备上打开。');
    expect(testI18n.t('errors.documentTooManyPages')).toBe('文档页数过多，无法生成预览。');
    expect(testI18n.t('qna.title')).toBe('问答');
    expect(testI18n.t('qna.documentQna')).toBe('文档问答');
    expect(testI18n.t('qna.openDocumentQna')).toBe('打开此文档问答');
    expect(testI18n.t('qna.askPlaceholder')).toBe('提问...');
    expect(testI18n.t('qna.questionSent')).toBe('问题已发送。');
    expect(testI18n.t('uploads.uploading', { count: 2 })).toBe('正在上传 2 个文件...');
    expect(testI18n.t('uploads.allComplete')).toBe('所有上传已完成！');
    expect(testI18n.t('uploads.failedCount', { count: 1 })).toBe('1 个文件上传失败。');
    expect(testI18n.t('uploads.overallProgress')).toBe('总体进度');

    // Russian
    await testI18n.changeLanguage('ru');
    expect(testI18n.t('documents.folderCreatedSuccess', { name: 'Projects' })).toBe('Папка «Projects» успешно создана.');
    expect(testI18n.t('documents.requestFiles')).toBe('Собрать файлы');
    expect(testI18n.t('documents.copy')).toBe('Копировать');
    expect(testI18n.t('documents.copyingItem', { name: 'Doc.pdf' })).toBe('Копирование «Doc.pdf»...');
    expect(testI18n.t('documents.copySuccess', { name: 'Doc.pdf' })).toBe('«Doc.pdf» успешно скопирован.');
    expect(testI18n.t('documents.deleteConfirmTitleName', { name: 'Report.pdf' })).toBe('Переместить «Report.pdf» в корзину?');
    expect(testI18n.t('documents.moveToTrash')).toBe('В корзину');
    expect(testI18n.t('documents.deleteItemSuccess', { name: 'Report.pdf' })).toBe('«Report.pdf» успешно удален.');
    expect(testI18n.t('documents.uploadedBy', { name: 'Alice', email: 'alice@example.com' })).toBe('Загружено Alice (alice@example.com)');
    expect(testI18n.t('documents.me')).toBe('Я');
    expect(testI18n.t('cloudImport.title', { provider: 'Dropbox' })).toBe('Импортировать из Dropbox');
    expect(testI18n.t('cloudImport.import')).toBe('Импортировать');
    expect(testI18n.t('links.statusToggleSuccess', { name: 'Public Link', status: testI18n.t('links.activeStatus') })).toBe('Ссылка «Public Link» теперь активна.');
    expect(testI18n.t('links.copiedToClipboard')).toBe('Ссылка скопирована в буфер обмена!');
    expect(testI18n.t('fileRequests.copyLinkSuccess')).toBe('Ссылка скопирована в буфер обмена!');
    expect(testI18n.t('errors.linkRequiresEmail')).toBe('Для просмотра этой ссылки требуется адрес электронной почты.');
    expect(testI18n.t('errors.linkPasswordProtected')).toBe('Эта ссылка защищена паролем. Пожалуйста, введите пароль для продолжения.');
    expect(testI18n.t('viewer.previousPage')).toBe('Предыдущая страница');
    expect(testI18n.t('viewer.toggleFullscreen')).toBe('На весь экран');
    expect(testI18n.t('viewer.view')).toBe('Просмотр');
    expect(testI18n.t('viewer.download')).toBe('Скачать');
    expect(testI18n.t('viewer.prevFile')).toBe('Пред. файл');
    expect(testI18n.t('viewer.nextFileLabel')).toBe('След. файл');
    expect(testI18n.t('viewer.collapseSidebar')).toBe('Свернуть панель');
    expect(testI18n.t('viewer.previewUnavailable')).toBe('Предпросмотр недоступен');
    expect(testI18n.t('viewer.previewNotAvailableNotice')).toBe('Этот тип файла недоступен для онлайн-просмотра. Скачайте файл и откройте его на своем устройстве.');
    expect(testI18n.t('errors.documentTooManyPages')).toBe('В документе слишком много страниц для создания предпросмотра.');
    expect(testI18n.t('qna.title')).toBe('Вопросы и ответы');
    expect(testI18n.t('qna.documentQna')).toBe('Вопросы по документу');
    expect(testI18n.t('qna.openDocumentQna')).toBe('Открыть вопросы по этому документу');
    expect(testI18n.t('qna.askPlaceholder')).toBe('Задать вопрос...');
    expect(testI18n.t('qna.questionSent')).toBe('Вопрос отправлен.');
    expect(testI18n.t('uploads.uploading', { count: 2 })).toBe('Загрузка 2 файлов...');
    expect(testI18n.t('uploads.allComplete')).toBe('Все загрузки завершены!');
    expect(testI18n.t('uploads.failedCount', { count: 1 })).toBe('Не удалось загрузить 1 файл.');
    expect(testI18n.t('uploads.overallProgress')).toBe('Общий прогресс');

    // French
    await testI18n.changeLanguage('fr');
    expect(testI18n.t('documents.folderCreatedSuccess', { name: 'Projects' })).toBe('Dossier "Projects" créé avec succès.');
    expect(testI18n.t('documents.requestFiles')).toBe('Demander des fichiers');
    expect(testI18n.t('documents.copy')).toBe('Copier');
    expect(testI18n.t('documents.copyingItem', { name: 'Doc.pdf' })).toBe('Copie de "Doc.pdf"...');
    expect(testI18n.t('documents.copySuccess', { name: 'Doc.pdf' })).toBe('"Doc.pdf" a été copié avec succès.');
    expect(testI18n.t('documents.deleteConfirmTitleName', { name: 'Report.pdf' })).toBe('Déplacer "Report.pdf" vers la corbeille ?');
    expect(testI18n.t('documents.moveToTrash')).toBe('Déplacer vers la corbeille');
    expect(testI18n.t('documents.deleteItemSuccess', { name: 'Report.pdf' })).toBe('"Report.pdf" supprimé avec succès.');
    expect(testI18n.t('documents.uploadedBy', { name: 'Alice', email: 'alice@example.com' })).toBe('Téléversé par Alice (alice@example.com)');
    expect(testI18n.t('documents.me')).toBe('Moi');
    expect(testI18n.t('cloudImport.title', { provider: 'Dropbox' })).toBe('Importer depuis Dropbox');
    expect(testI18n.t('cloudImport.import')).toBe('Importer');
    expect(testI18n.t('links.statusToggleSuccess', { name: 'Public Link', status: testI18n.t('links.activeStatus') })).toBe('Le lien "Public Link" est désormais actif.');
    expect(testI18n.t('links.copiedToClipboard')).toBe('Lien copié dans le presse-papiers !');
    expect(testI18n.t('fileRequests.copyLinkSuccess')).toBe('Lien copié dans le presse-papiers !');
    expect(testI18n.t('errors.linkRequiresEmail')).toBe('Ce lien nécessite une adresse e-mail pour être consulté.');
    expect(testI18n.t('errors.linkPasswordProtected')).toBe('Ce lien est protégé par mot de passe. Veuillez entrer le mot de passe pour continuer.');
    expect(testI18n.t('viewer.previousPage')).toBe('Page précédente');
    expect(testI18n.t('viewer.toggleFullscreen')).toBe('Plein écran');
    expect(testI18n.t('viewer.view')).toBe('Afficher');
    expect(testI18n.t('viewer.download')).toBe('Télécharger');
    expect(testI18n.t('viewer.prevFile')).toBe('Fichier précédent');
    expect(testI18n.t('viewer.nextFileLabel')).toBe('Fichier suivant');
    expect(testI18n.t('viewer.collapseSidebar')).toBe('Réduire la barre latérale');
    expect(testI18n.t('viewer.previewUnavailable')).toBe('Aperçu non disponible');
    expect(testI18n.t('viewer.previewNotAvailableNotice')).toBe("Ce type de fichier n'est pas disponible pour l'aperçu en ligne. Téléchargez le fichier et ouvrez-le sur votre appareil.");
    expect(testI18n.t('errors.documentTooManyPages')).toBe('Le document comporte trop de pages pour générer un aperçu.');
    expect(testI18n.t('qna.title')).toBe('Q&R');
    expect(testI18n.t('qna.documentQna')).toBe('Q&R du document');
    expect(testI18n.t('qna.openDocumentQna')).toBe('Ouvrir les Q&R pour ce document');
    expect(testI18n.t('qna.askPlaceholder')).toBe('Poser une question...');
    expect(testI18n.t('qna.questionSent')).toBe('Question envoyée.');
    expect(testI18n.t('uploads.uploading', { count: 2 })).toBe('Téléversement de 2 fichiers...');
    expect(testI18n.t('uploads.allComplete')).toBe('Tous les téléversements sont terminés !');
    expect(testI18n.t('uploads.failedCount', { count: 1 })).toBe('1 téléversement a échoué.');
    expect(testI18n.t('uploads.overallProgress')).toBe('Progression globale');
  });

  it('translates raw backend Google Drive token expired error message using errorTranslator', async () => {
    const rawError = {
      response: {
        data: {
          detail: 'Failed to access Google Drive. Your authorization token may have expired or been revoked. Please reconnect your account.',
        },
      },
    };

    await appI18n.changeLanguage('en');
    expect(getLocalizedErrorMessage(rawError)).toBe('Failed to access Google Drive. Your authorization token may have expired or been revoked. Please reconnect your account.');

    await appI18n.changeLanguage('zh-hans');
    expect(getLocalizedErrorMessage(rawError)).toBe('无法访问 Google Drive。您的授权令牌可能已过期或已被撤销。请重新连接您的账户。');

    await appI18n.changeLanguage('ru');
    expect(getLocalizedErrorMessage(rawError)).toBe('Не удалось получить доступ к Google Drive. Срок действия токена авторизации истёк или он был отозван. Пожалуйста, подключите аккаунт заново.');

    await appI18n.changeLanguage('de');
    expect(getLocalizedErrorMessage(rawError)).toBe('Fehler beim Zugriff auf Google Drive. Ihr Autorisierungs-Token ist möglicherweise abgelaufen oder wurde widerrufen. Bitte verbinden Sie Ihr Konto erneut.');

    await appI18n.changeLanguage('fr');
    expect(getLocalizedErrorMessage(rawError)).toBe('Échec de l\'accès à Google Drive. Votre jeton d\'autorisation a peut-être expiré ou a été révoqué. Veuillez reconnecter votre compte.');

    await appI18n.changeLanguage('nl');
    expect(getLocalizedErrorMessage(rawError)).toBe('Geen toegang tot Google Drive. Uw autorisatietoken is mogelijk verlopen of ingetrokken. Koppel uw account opnieuw.');

    // Dynamic storage quota errors
    const quotaError = {
      response: { data: { detail: 'Uploading this file would exceed your storage quota of 10 MB.' } },
    };
    await appI18n.changeLanguage('en');
    expect(getLocalizedErrorMessage(quotaError)).toBe('Uploading this file would exceed your storage quota of 10 MB.');
    await appI18n.changeLanguage('zh-hans');
    expect(getLocalizedErrorMessage(quotaError)).toBe('上传此文件将超过您的存储配额 (10 MB)。');
    await appI18n.changeLanguage('de');
    expect(getLocalizedErrorMessage(quotaError)).toBe('Das Hochladen dieser Datei würde Ihr Speicherkontingent von 10 MB überschreiten.');
    await appI18n.changeLanguage('ru');
    expect(getLocalizedErrorMessage(quotaError)).toBe('Загрузка этого файла превысит вашу квоту хранилища в 10 МБ.');
    await appI18n.changeLanguage('fr');
    expect(getLocalizedErrorMessage(quotaError)).toBe('Le téléversement de ce fichier dépasserait votre quota de stockage de 10 Mo.');
    await appI18n.changeLanguage('nl');
    expect(getLocalizedErrorMessage(quotaError)).toBe('Door dit bestand te uploaden zou uw opslagquotum van 10 MB worden overschreden.');

    // Dynamic dataroom storage limit errors
    const dataroomQuotaError = {
      response: { data: { detail: 'Uploading this file would exceed the Dataroom storage limit of 50 MB.' } },
    };
    await appI18n.changeLanguage('en');
    expect(getLocalizedErrorMessage(dataroomQuotaError)).toBe('Uploading this file would exceed the Dataroom storage limit of 50 MB.');
    await appI18n.changeLanguage('zh-hans');
    expect(getLocalizedErrorMessage(dataroomQuotaError)).toBe('上传此文件将超过该数据室的存储容量上限 (50 MB)。');
    await appI18n.changeLanguage('de');
    expect(getLocalizedErrorMessage(dataroomQuotaError)).toBe('Das Hochladen dieser Datei würde das Dataroom-Speicherlimit von 50 MB überschreiten.');
    await appI18n.changeLanguage('ru');
    expect(getLocalizedErrorMessage(dataroomQuotaError)).toBe('Загрузка этого файла превысит лимит хранилища датарума в 50 МБ.');
    await appI18n.changeLanguage('fr');
    expect(getLocalizedErrorMessage(dataroomQuotaError)).toBe('Le téléversement de ce fichier dépasserait la limite de stockage de la dataroom de 50 Mo.');

    // LinkSheet & Dataroom toast translations
    await appI18n.changeLanguage('en');
    expect(appI18n.t('linkSheet.linkCreated')).toBe('Link created successfully.');
    expect(appI18n.t('linkSheet.linkUpdated')).toBe('Link updated successfully.');
    expect(appI18n.t('datarooms.permissionsUpdated')).toBe('Permissions updated successfully.');
    expect(appI18n.t('datarooms.nameUpdated')).toBe('Dataroom name updated.');
    expect(appI18n.t('datarooms.bannerUpdated')).toBe('Banner updated.');
    expect(appI18n.t('datarooms.themeColorsUpdated')).toBe('Theme colors updated.');
    expect(appI18n.t('datarooms.displaySettingsUpdated')).toBe('Display settings updated.');
    expect(appI18n.t('datarooms.qnaSettingsUpdated')).toBe('Q&A settings updated.');
    await appI18n.changeLanguage('zh-hans');
    expect(appI18n.t('linkSheet.linkCreated')).toBe('链接创建成功。');
    expect(appI18n.t('linkSheet.linkUpdated')).toBe('链接更新成功。');
    expect(appI18n.t('datarooms.permissionsUpdated')).toBe('权限更新成功。');
    expect(appI18n.t('datarooms.nameUpdated')).toBe('数据室名称已更新。');
    expect(appI18n.t('datarooms.bannerUpdated')).toBe('横幅已更新。');
    expect(appI18n.t('datarooms.themeColorsUpdated')).toBe('主题颜色已更新。');
    expect(appI18n.t('datarooms.displaySettingsUpdated')).toBe('显示设置已更新。');
    expect(appI18n.t('datarooms.qnaSettingsUpdated')).toBe('问答设置已更新。');
    await appI18n.changeLanguage('de');
    expect(appI18n.t('linkSheet.linkCreated')).toBe('Link erfolgreich erstellt.');
    expect(appI18n.t('linkSheet.linkUpdated')).toBe('Link erfolgreich aktualisiert.');
    expect(appI18n.t('datarooms.permissionsUpdated')).toBe('Berechtigungen erfolgreich aktualisiert.');
    expect(appI18n.t('datarooms.nameUpdated')).toBe('Name des Datenraums aktualisiert.');
    expect(appI18n.t('datarooms.bannerUpdated')).toBe('Banner aktualisiert.');
    expect(appI18n.t('datarooms.themeColorsUpdated')).toBe('Designfarben aktualisiert.');
    expect(appI18n.t('datarooms.displaySettingsUpdated')).toBe('Anzeigeeinstellungen aktualisiert.');
    expect(appI18n.t('datarooms.qnaSettingsUpdated')).toBe('Fragen & Antworten-Einstellungen aktualisiert.');
    await appI18n.changeLanguage('ru');
    expect(appI18n.t('linkSheet.linkCreated')).toBe('Ссылка успешно создана.');
    expect(appI18n.t('linkSheet.linkUpdated')).toBe('Ссылка успешно обновлена.');
    expect(appI18n.t('datarooms.permissionsUpdated')).toBe('Разрешения успешно обновлены.');
    expect(appI18n.t('datarooms.nameUpdated')).toBe('Название датарума обновлено.');
    expect(appI18n.t('datarooms.bannerUpdated')).toBe('Баннер обновлен.');
    expect(appI18n.t('datarooms.themeColorsUpdated')).toBe('Цвета темы обновлены.');
    expect(appI18n.t('datarooms.displaySettingsUpdated')).toBe('Настройки отображения обновлены.');
    expect(appI18n.t('datarooms.qnaSettingsUpdated')).toBe('Настройки вопросов и ответов обновлены.');
    await appI18n.changeLanguage('fr');
    expect(appI18n.t('linkSheet.linkCreated')).toBe('Lien créé avec succès.');
    expect(appI18n.t('linkSheet.linkUpdated')).toBe('Lien mis à jour avec succès.');
    expect(appI18n.t('datarooms.permissionsUpdated')).toBe('Autorisations mises à jour avec succès.');
    expect(appI18n.t('datarooms.nameUpdated')).toBe('Nom de la dataroom mis à jour.');
    expect(appI18n.t('datarooms.bannerUpdated')).toBe('Bannière mise à jour.');
    expect(appI18n.t('datarooms.themeColorsUpdated')).toBe('Couleurs du thème mises à jour.');
    expect(appI18n.t('datarooms.displaySettingsUpdated')).toBe('Paramètres d\'affichage mis à jour.');
    expect(appI18n.t('datarooms.qnaSettingsUpdated')).toBe('Paramètres de Q&R mis à jour.');

    // Fallback when error has no detail and no fallbackKey
    await appI18n.changeLanguage('en');
    expect(getLocalizedErrorMessage({})).toBe('An unexpected error occurred.');

    // DRF field-level validation errors
    const fieldError = {
      response: {
        data: {
          custom_file_size_quota_mb: ['A valid integer is required.'],
        },
      },
    };
    expect(getLocalizedErrorMessage(fieldError)).toBe('custom file size quota mb: A valid integer is required.');

    const nonFieldError = {
      response: {
        data: {
          non_field_errors: ['Invalid credentials.'],
        },
      },
    };
    expect(getLocalizedErrorMessage(nonFieldError)).toBe('Invalid credentials.');

    await appI18n.changeLanguage('zh-hans');
    expect(getLocalizedErrorMessage({})).toBe('发生意外错误。');

    await appI18n.changeLanguage('ru');
    expect(getLocalizedErrorMessage({})).toBe('Произошла непредвиденная ошибка.');

    await appI18n.changeLanguage('de');
    expect(getLocalizedErrorMessage({})).toBe('Ein unerwarteter Fehler ist aufgetreten.');

    await appI18n.changeLanguage('fr');
    expect(getLocalizedErrorMessage({})).toBe('Une erreur inattendue est survenue.');
  });

  it('formats dates localized according to current i18n language', async () => {
    const testDate = new Date('2026-08-10T00:00:00Z');

    await appI18n.changeLanguage('en');
    const formattedEn = formatDate(testDate);
    expect(formattedEn).toBe('Aug 10, 2026');

    await appI18n.changeLanguage('zh-hans');
    const formattedZh = formatDate(testDate);
    expect(formattedZh).toContain('2026');

    await appI18n.changeLanguage('de');
    const formattedDe = formatDate(testDate);
    expect(formattedDe).toBe('10. Aug. 2026');
    expect(formattedDe).not.toBe(formattedEn);

    await appI18n.changeLanguage('fr');
    const formattedFr = formatDate(testDate);
    expect(formattedFr).toBe('10 août 2026');
    expect(formattedFr).not.toBe(formattedEn);

    await appI18n.changeLanguage('nl');
    const formattedNl = formatDate(testDate);
    expect(formattedNl).toBe('10 aug. 2026');
    expect(formattedNl).not.toBe(formattedEn);

    // Relative date test (e.g. 60 days ago)
    const pastDate = new Date(Date.now() - 60 * 24 * 60 * 60 * 1000);

    await appI18n.changeLanguage('en');
    const relativeEn = formatRelativeTime(pastDate);
    expect(relativeEn).toContain('ago');

    await appI18n.changeLanguage('zh-hans');
    const relativeZh = formatRelativeTime(pastDate);
    expect(relativeZh).toContain('前');

    await appI18n.changeLanguage('ru');
    const relativeRu = formatRelativeTime(pastDate);
    expect(relativeRu).toContain('назад');

    await appI18n.changeLanguage('de');
    const relativeDe = formatRelativeTime(pastDate);
    expect(relativeDe).toContain('vor');

    await appI18n.changeLanguage('fr');
    const relativeFr = formatRelativeTime(pastDate);
    expect(relativeFr).toContain('il y a');

    await appI18n.changeLanguage('nl');
    const relativeNl = formatRelativeTime(pastDate);
    expect(relativeNl).toContain('geleden');

    // Options merging tests
    await appI18n.changeLanguage('en');
    const withIncludeSeconds = formatRelativeTime(pastDate, { includeSeconds: true });
    expect(withIncludeSeconds).toContain('ago'); // addSuffix defaults to true when options has partial keys

    const withAddSuffixFalse = formatRelativeTime(pastDate, { addSuffix: false });
    expect(withAddSuffixFalse).not.toContain('ago'); // explicit addSuffix: false is respected

    // Edge cases
    expect(formatDate(0)).toBeTruthy();
    expect(formatDate(null)).toBe('');
    expect(formatRelativeTime(null)).toBe('');

    // Restore default locale
    await appI18n.changeLanguage('en');
  });

  it('translates folder sync quota and unlink error messages across locales', async () => {
    await appI18n.changeLanguage('zh-hans');
    expect(
      getLocalizedErrorMessage({
        response: {
          data: {
            detail: 'Uploading this file would exceed the Dataroom storage limit of 25 MB.',
          },
        },
      })
    ).toBe('上传此文件将超过该数据室的存储容量上限 (25 MB)。');
    expect(
      getLocalizedErrorMessage({
        response: {
          data: {
            detail: 'Syncing this folder would exceed the Dataroom storage limit of 25 MB.',
          },
        },
      })
    ).toBe('同步此文件夹将超过该数据室的存储容量上限 (25 MB)。');
    expect(
      getLocalizedErrorMessage({
        response: {
          data: {
            detail: 'Adding these items would exceed the Dataroom storage limit of 25 MB.',
          },
        },
      })
    ).toBe('添加所选项目将超过该数据室的存储容量上限 (25 MB)。');
    expect(
      getLocalizedErrorMessage({
        response: {
          data: {
            detail: 'Only top-level synced folders can be unlinked. Unlink the parent synced folder instead.',
          },
        },
      })
    ).toBe('仅支持解除顶层同步文件夹的关联，请直接解除其父级同步文件夹。');

    await appI18n.changeLanguage('en');
  });

  it('translates password-protected PDF preview error across all 6 locales', async () => {
    const rawError = 'Password-protected PDFs cannot be previewed.';
    const expectedByLocale = {
      en: 'Password-protected PDFs cannot be previewed.',
      'zh-hans': '受密码保护的 PDF 无法预览。',
      de: 'Passwortgeschützte PDF-Dateien können nicht in der Vorschau angezeigt werden.',
      fr: 'Les fichiers PDF protégés par mot de passe ne peuvent pas être prévisualisés.',
      nl: 'Met een wachtwoord beveiligde PDF-bestanden kunnen niet worden voorvertoond.',
      ru: 'Защищённые паролем PDF-файлы нельзя просмотреть в предпросмотре.',
    };

    try {
      for (const [lng, expected] of Object.entries(expectedByLocale)) {
        await appI18n.changeLanguage(lng);
        expect(getLocalizedErrorMessage(rawError)).toBe(expected);
      }
    } finally {
      await appI18n.changeLanguage('en');
    }
  });

  it('translates password-protected Office document preview error across all 6 locales', async () => {
    const rawError = 'Password-protected Office documents cannot be previewed.';
    const expectedByLocale = {
      en: 'Password-protected Office documents cannot be previewed.',
      'zh-hans': '受密码保护的 Office 文档无法预览。',
      de: 'Passwortgeschützte Office-Dokumente können nicht in der Vorschau angezeigt werden.',
      fr: 'Les documents Office protégés par mot de passe ne peuvent pas être prévisualisés.',
      nl: 'Met een wachtwoord beveiligde Office-documenten kunnen niet worden voorvertoond.',
      ru: 'Защищённые паролем документы Office нельзя просмотреть в предпросмотре.',
    };

    try {
      for (const [lng, expected] of Object.entries(expectedByLocale)) {
        await appI18n.changeLanguage(lng);
        expect(getLocalizedErrorMessage(rawError)).toBe(expected);
      }
    } finally {
      await appI18n.changeLanguage('en');
    }
  });

  it('provides synced workspace banner translations across all 6 locales without missing keys', async () => {
    const testI18n = createTestI18n();
    const locales = ['en', 'zh-hans', 'de', 'fr', 'nl', 'ru'];

    for (const lng of locales) {
      await testI18n.changeLanguage(lng);
      for (const count of [1, 2, 5]) {
        const direct = testI18n.t('documents.syncedBannerDirect', { count });
        expect(direct).not.toBe('documents.syncedBannerDirect');
        expect(direct).toContain(String(count));
      }
    }
  });
});

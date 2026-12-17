/* LargeMicrographEditor.exe
 * 같은 폴더의 python\pythonw.exe 로 app\main.py 를 실행하는 작은 실행 파일.
 * 실행 파일 위로 사진을 끌어다 놓으면 그 사진을 열고 시작함 (인자를 그대로 넘김).
 * GitHub Actions(Windows)에서 MSVC로 빌드: cl /utf-8 /O2 /MT launcher.c launcher.res
 */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>

#define TITLE L"대용량 현미경 사진 편집기 (Large Micrograph Editor)"

static void fail(const wchar_t *msg)
{
    MessageBoxW(NULL, msg, TITLE, MB_ICONERROR | MB_OK);
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, PWSTR cmdLine, int nShow)
{
    wchar_t dir[32768];
    DWORD n = GetModuleFileNameW(NULL, dir, 32768);
    if (n == 0 || n >= 32768) {
        fail(L"프로그램 위치를 알 수 없습니다.");
        return 1;
    }
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;

    size_t dl = wcslen(dir);
    const wchar_t *args = cmdLine ? cmdLine : L"";
    size_t cap = dl * 2 + wcslen(args) + 96;
    wchar_t *exe = (wchar_t *)HeapAlloc(GetProcessHeap(), 0, (dl + 64) * sizeof(wchar_t));
    wchar_t *script = (wchar_t *)HeapAlloc(GetProcessHeap(), 0, (dl + 64) * sizeof(wchar_t));
    wchar_t *line = (wchar_t *)HeapAlloc(GetProcessHeap(), 0, cap * sizeof(wchar_t));
    if (!exe || !script || !line) return 1;
    swprintf(exe, dl + 64, L"%ls\\python\\pythonw.exe", dir);
    swprintf(script, dl + 64, L"%ls\\app\\main.py", dir);

    if (GetFileAttributesW(exe) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        fail(L"python 폴더 또는 app 폴더를 찾을 수 없습니다.\n\n"
             L"ZIP 파일 안에서 바로 실행하지 말고, 압축을 모두 푼 폴더에서\n"
             L"LargeMicrographEditor.exe 를 실행해 주세요.");
        return 1;
    }
    swprintf(line, cap, L"\"%ls\" \"%ls\" %ls", exe, script, args);

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessW(exe, line, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        fail(L"프로그램을 시작하지 못했습니다. (python\\pythonw.exe 실행 실패)\n"
             L"백신 프로그램이 막았는지 확인하거나, run_debug.bat 으로 실행해 오류 내용을 확인해 주세요.");
        return 1;
    }
    AllowSetForegroundWindow(pi.dwProcessId);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}

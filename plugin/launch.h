// Opens the coach window when the game starts. The coach saves its own path in
// BakkesMod's data folder; without that file nothing is opened.
#pragma once
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>

// Needs WSAStartup first. The coach holds this port for as long as it is open.
inline bool coachIsOpen(unsigned short port) {
    SOCKET s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (s == INVALID_SOCKET) return true;  // can't tell, so don't open a second one
    sockaddr_in at{};
    at.sin_family = AF_INET;
    at.sin_port = htons(port);
    inet_pton(AF_INET, "127.0.0.1", &at.sin_addr);
    const bool taken = bind(s, reinterpret_cast<sockaddr*>(&at), sizeof at) != 0;
    closesocket(s);
    return taken;
}

// The saved path, or empty unless it is an existing coach.pyw.
inline std::filesystem::path savedCoach(const std::filesystem::path& file) {
    std::ifstream in(file, std::ios::binary);
    std::string text((std::istreambuf_iterator<char>(in)), {});
    while (!text.empty() && (text.back() == '\n' || text.back() == '\r')) text.pop_back();
    if (text.empty()) return {};
    const int n = MultiByteToWideChar(CP_UTF8, 0, text.data(), int(text.size()), nullptr, 0);
    std::wstring wide(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, text.data(), int(text.size()), wide.data(), n);
    const std::filesystem::path path(wide);
    std::error_code error;
    if (path.filename() != L"coach.pyw" || !std::filesystem::is_regular_file(path, error)) return {};
    return path;
}

// Explorer opens it like a double-click, so the coach isn't a child of the game.
inline bool openCoach(const std::filesystem::path& coach) {
    wchar_t windows[MAX_PATH];
    if (!GetWindowsDirectoryW(windows, MAX_PATH)) return false;
    const std::wstring exe = std::wstring(windows) + L"\\explorer.exe";
    std::wstring command = L"\"" + exe + L"\" \"" + coach.wstring() + L"\"";
    STARTUPINFOW si{};
    si.cb = sizeof si;
    PROCESS_INFORMATION pi{};
    if (!CreateProcessW(exe.c_str(), command.data(), nullptr, nullptr, FALSE, 0, nullptr, nullptr, &si, &pi))
        return false;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
}

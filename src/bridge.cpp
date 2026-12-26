#include "bridge.h"
#include <cstdio>

namespace echo {
namespace {

bool fileExists(const std::wstring& path) {
    const DWORD attributes = GetFileAttributesW(path.c_str());
    return attributes != INVALID_FILE_ATTRIBUTES && !(attributes & FILE_ATTRIBUTE_DIRECTORY);
}

std::wstring quote(const std::wstring& s) { return L"\"" + s + L"\""; }

}  // namespace

bool Bridge::start(const std::wstring& root, std::wstring* error, unsigned skip) {
    stop();

    const std::wstring script = root + L"\\python\\main.py";
    if (!fileExists(script)) {
        if (error) *error = L"Missing python\\main.py next to the program.";
        return false;
    }

    std::vector<std::wstring> candidates;
    const std::wstring bundled = root + L"\\runtime\\python.exe";
    if (fileExists(bundled)) candidates.push_back(quote(bundled));
    candidates.push_back(L"py -3");
    candidates.push_back(L"python");

    SECURITY_ATTRIBUTES sa{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    HANDLE childRead = nullptr, childWrite = nullptr, parentRead = nullptr, parentWrite = nullptr;
    if (!CreatePipe(&childRead, &parentWrite, &sa, 64 * 1024)) {
        if (error) *error = L"CreatePipe failed.";
        return false;
    }
    if (!CreatePipe(&parentRead, &childWrite, &sa, 64 * 1024)) {
        CloseHandle(childRead);
        CloseHandle(parentWrite);
        if (error) *error = L"CreatePipe failed.";
        return false;
    }
    SetHandleInformation(parentWrite, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation(parentRead, HANDLE_FLAG_INHERIT, 0);

    const std::wstring logPath = root + L"\\data\\host.log";
    CreateDirectoryW((root + L"\\data").c_str(), nullptr);
    SECURITY_ATTRIBUTES logSa{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    stderrFile_ = CreateFileW(logPath.c_str(), FILE_APPEND_DATA,
                              FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, &logSa, OPEN_ALWAYS,
                              FILE_ATTRIBUTE_NORMAL, nullptr);

    std::wstring lastError = L"Python was not found. Install Python 3.10 or newer and tick "
                             L"\"Add python.exe to PATH\".";
    for (std::size_t n = 0; n < candidates.size(); ++n) {
        const std::wstring& python = candidates[(n + skip) % candidates.size()];
        STARTUPINFOW si{};
        si.cb = sizeof(si);
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdInput = childRead;
        si.hStdOutput = childWrite;
        si.hStdError = stderrFile_ ? stderrFile_ : childWrite;

        PROCESS_INFORMATION pi{};
        std::wstring command = python + L" " + quote(script) + L" --host";
        std::vector<wchar_t> buffer(command.begin(), command.end());
        buffer.push_back(L'\0');

        const BOOL ok = CreateProcessW(nullptr, buffer.data(), nullptr, nullptr, TRUE,
                                       CREATE_NO_WINDOW, nullptr, root.c_str(), &si, &pi);
        if (!ok) {
            lastError = L"Could not start " + python + L" (error " +
                        std::to_wstring(GetLastError()) + L").";
            continue;
        }
        process_ = pi.hProcess;
        pid_ = pi.dwProcessId;
        CloseHandle(pi.hThread);
        python_ = python;
        break;
    }

    CloseHandle(childRead);
    CloseHandle(childWrite);

    if (!process_) {
        CloseHandle(parentWrite);
        CloseHandle(parentRead);
        if (stderrFile_) {
            CloseHandle(stderrFile_);
            stderrFile_ = nullptr;
        }
        if (error) *error = lastError;
        return false;
    }

    toChild_ = parentWrite;
    fromChild_ = parentRead;
    stop_ = false;
    reader_ = std::thread([this] { readerLoop(); });
    return true;
}

void Bridge::readerLoop() {
    std::vector<char> buffer(8192);
    while (!stop_) {
        DWORD available = 0;
        if (!PeekNamedPipe(fromChild_, nullptr, 0, nullptr, &available, nullptr)) break;
        if (available == 0) {
            Sleep(4);
            continue;
        }
        DWORD read = 0;
        if (!ReadFile(fromChild_, buffer.data(), DWORD(buffer.size()), &read, nullptr) || read == 0)
            break;
        std::unique_lock<std::mutex> lock(mutex_);
        const bool wasEmpty = queue_.empty();
        pending_.append(buffer.data(), read);
        std::size_t newline;
        while ((newline = pending_.find('\n')) != std::string::npos) {
            std::string line = pending_.substr(0, newline);
            pending_.erase(0, newline + 1);
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (!line.empty()) queue_.push_back(std::move(line));
        }
        if (queue_.size() > 512) queue_.erase(queue_.begin(), queue_.begin() + 256);
        const bool wake = wasEmpty && !queue_.empty();
        lock.unlock();
        if (wake && window_) PostMessageW(window_, message_, 0, 0);
    }
}

bool Bridge::exited() const {
    return process_ && WaitForSingleObject(process_, 0) == WAIT_OBJECT_0;
}

int Bridge::exitCode() const {
    if (!process_) return -1;
    DWORD code = 0;
    GetExitCodeProcess(process_, &code);
    return int(code);
}

bool Bridge::send(const std::string& line) {
    if (!toChild_) return false;
    std::string payload = line;
    payload.push_back('\n');
    DWORD written = 0;
    return WriteFile(toChild_, payload.data(), DWORD(payload.size()), &written, nullptr) != 0;
}

bool Bridge::receive(std::string& line) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (queue_.empty()) return false;
    line = std::move(queue_.front());
    queue_.erase(queue_.begin());
    return true;
}

void Bridge::stop() {
    stop_ = true;
    if (process_) TerminateProcess(process_, 0);
    // The reader must be gone before its pipe handle is closed under it.
    if (reader_.joinable()) reader_.join();
    for (HANDLE* handle : {&process_, &toChild_, &fromChild_, &stderrFile_}) {
        if (*handle) {
            CloseHandle(*handle);
            *handle = nullptr;
        }
    }
    // A half-received line from the old process must not prefix the next one.
    std::lock_guard<std::mutex> lock(mutex_);
    queue_.clear();
    pending_.clear();
}

}  // namespace echo

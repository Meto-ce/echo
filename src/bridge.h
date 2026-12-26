// Runs the Python logic process and exchanges one JSON object per line with it.
#pragma once
#include <windows.h>
#include <atomic>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace echo {

class Bridge {
public:
    ~Bridge() { stop(); }

    // Starts `python <script> --host` from the given root folder.
    // `skip` passes over launchers that started but died before drawing anything.
    bool start(const std::wstring& root, std::wstring* error, unsigned skip = 0);
    // Posts `message` to `window` whenever a new line is waiting.
    void notify(HWND window, UINT message) { window_ = window; message_ = message; }
    void stop();

    bool running() const { return process_ != nullptr; }
    // Sends one JSON line. Silently drops the frame if the pipe is gone.
    bool send(const std::string& line);
    // Pops the next complete line received from Python. Empty when nothing is waiting.
    bool receive(std::string& line);

    const std::wstring& pythonPath() const { return python_; }
    bool exited() const;
    int exitCode() const;

private:
    void readerLoop();
    void log(const std::string& text);

    HWND window_{};
    UINT message_{};
    HANDLE process_{};
    HANDLE toChild_{};
    HANDLE fromChild_{};
    HANDLE stderrFile_{};
    DWORD pid_{};
    std::wstring python_;
    std::thread reader_;
    std::atomic<bool> stop_{false};
    std::mutex mutex_;
    std::vector<std::string> queue_;
    std::string pending_;
};

}  // namespace echo

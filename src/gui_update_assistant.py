import os
import shutil
import re
import time
import threading
import queue
import requests
import hashlib
from urllib.parse import urlsplit
import tkinter as tk
from tkinter import ttk, messagebox

GAP_S = 8
GAP_M = 10
GAP_L = 16
GAP_XL = 20


class UpdateAssistantWindow:
    def __init__(self, parent, container_root_path):
        self.parent = parent
        self.container_root_path = container_root_path
        self.fortnite_game_path = os.path.join(
            self.container_root_path, "Data/Documents/FortniteGame")
        self.log_path = os.path.join(
            self.fortnite_game_path, "Saved/Logs/FortniteGame.log")
        self.chunk_download_dir_path_relative = "PersistentDownloadDir/ChunkDownload"

        self.window = tk.Toplevel(parent)
        self.window.title("Update Assistant")
        # Let the window size itself based on content, but set a reasonable minimum
        self.window.minsize(700, 400)

        # Make it modal
        self.window.transient(parent)
        self.window.grab_set()

        self.cancel_event = None
        self.queue = None
        self.window.protocol("WM_DELETE_WINDOW", self.on_closing)

        self._setup_ui()

    def _setup_ui(self):
        # Main layout container with padding
        main_frame = ttk.Frame(self.window, padding=GAP_L)
        main_frame.pack(fill="both", expand=True)

        # Header Section
        header_frame = ttk.Frame(main_frame)
        header_frame.pack(fill="x", pady=(0, GAP_L))

        ttk.Label(
            header_frame,
            text="1. Download, sideload, patch and run Fortnite as usual. Make sure Fortnite starts updating.\n"
            + "2. Press the Start button below. Watch Update Assistant do its magic.\n"
            + "3. It’s fine if Fortnite still shows some update errors. Just wait and let it retry.\n"
            + "4. If something goes wrong, restart Fortnite first, then start Update Assistant again.",
            wraplength=650,
            foreground="gray").pack(anchor="w")

        # Log Section
        log_frame = ttk.Frame(main_frame)
        log_frame.pack(fill="both", expand=True, pady=(0, GAP_M))

        log = tk.Text(log_frame, wrap=tk.WORD,
                      highlightthickness=0, height=15, padx=10, pady=5)
        log.pack(side="left", fill="both", expand=True)
        log["state"] = "disabled"

        # Scrollbar for log
        scrollbar = ttk.Scrollbar(log_frame, command=log.yview)
        scrollbar.pack(side="right", fill="y")
        log["yscrollcommand"] = scrollbar.set

        self.log_control = log

        # Footer / Action Section
        footer_frame = ttk.Frame(main_frame)
        footer_frame.pack(fill="x")

        self.start_stop_button = ttk.Button(
            footer_frame,
            text="Start",
            command=self.start_stop,
            default="active")
        self.start_stop_button.pack(
            side="left",
            padx=(0, GAP_S)
        )

        ttk.Button(
            footer_frame,
            text="Close",
            command=self.on_closing
        ).pack(
            side="right",
            padx=(0, GAP_S)
        )

    def on_closing(self):
        if self.cancel_event is not None:
            messagebox.showwarning(
                "Quit", "Please stop Update Assistant first")
            return False
        self.window.destroy()

    def start_stop(self):
        if self.start_stop_button["text"] == "Start":
            self.start_stop_button["text"] = "Stop"
            self.log_control["state"] = "normal"
            self.log_control.delete("1.0", tk.END)
            self.log_control["state"] = "disabled"
            self.queue = queue.Queue()
            self.cancel_event = threading.Event()
            threading.Thread(
                target=self.assistant_thread,
                kwargs={
                    "queue": self.queue,
                    "cancel_event": self.cancel_event,
                },
                daemon=True
            ).start()
            self.process_queue()
        else:
            if self.cancel_event is not None:
                self.cancel_event.set()

    def process_queue(self):
        try:
            while True:
                message = self.queue.get_nowait()
                if message["param"] is not None:
                    getattr(self, message["method"])(message["param"])
                else:
                    getattr(self, message["method"])()
                self.queue.task_done()
        except queue.Empty:
            if self.start_stop_button["text"] != "Start":
                self.parent.after(100, self.process_queue)
        except Exception as e:
            print(f"Error processing queue: {e}")
            if self.start_stop_button["text"] != "Start":
                self.parent.after(100, self.process_queue)

    def log(self, msg):
        log = self.log_control
        log["state"] = "normal"
        log.insert("end", msg + "\n")
        log["state"] = "disabled"
        log.see("end")

    def log_replace(self, msg):
        log = self.log_control
        log["state"] = "normal"
        try:
            log.delete("end-2l", "end-1l")
        except tk.TclError:
            # Not enough content yet to delete a full prior line safely
            pass
        log.insert("end", msg + "\n")
        log["state"] = "disabled"

    def assistant_complete(self):
        self.start_stop_button["text"] = "Start"
        self.log_control.see("end")
        self.cancel_event = None

    def assistant_thread(self, cancel_event=None, queue=None):
        def q(method, param=None):
            if queue:
                queue.put({'method': method, 'param': param})

        q("log", "Starting with container root:\n" +
          self.container_root_path + "\n\n")

        # We are looking for lines that look like this (no newlines inside):
        # [2026.01.29-20.38.17:758][339]LogFortInstallBundleManager: Display: InstallBundleSourceBPS:
        # Requesting Chunk qeDsSnQHw2wJeIxz5kOVumRPY1HCww-QqKOjOWbQghXYVuDVkiRU9NZRiYLNw_CosmeticPreInstall.delta.chunkdb
        # from CDN for Request CosmeticPreInstall [1/1]: 18915205
        # https://egdownload.fastly-edge.com/Builds/Fortnite/Content/CloudDir/ChunkDbs/qeDsSnQHw2wJeIxz5kOVumRPY1HCww-
        # QqKOjOWbQghXYVuDVkiRU9NZRiYLNw_CosmeticPreInstall.delta.chunkdb [ChunkDb]
        regex = re.compile(r"^.*LogFortInstallBundleManager: Display: InstallBundleSourceBPS: Requesting Chunk " +
                           r"[^\s]* from CDN for Request (\S*) .* (\d+) (https://.*) \[(ChunkDb|Direct Install)\]$",
                           re.MULTILINE)
        prev_logfile_content = ""
        download_config = None
        start_pos = 0
        count = 0
        while True:
            count += 1
            if cancel_event is not None and cancel_event.is_set():
                q("log", "\nAborted")
                q("assistant_complete")
                return
            try:
                with open(self.log_path, "r", encoding="utf-8") as file:
                    logfile_content = file.read()
            except FileNotFoundError:
                q("log",
                  f"\n--------------\nERROR: The Fortnite log file '{self.log_path}' was not found")
                break
            except Exception as e:
                q("log",
                  f"\n--------------\nUNEXPECTED ERROR while reading the Fortnite log file: {e}")
                break

            search_str = logfile_content
            if not logfile_content.startswith(prev_logfile_content):
                search_str = logfile_content
                start_pos = 0
                download_config = None
                q("log", "--------------")
                q("log", "LOG FILE RESET: The Fortnite log file was rewritten, trying to start over")
                q("log", "--------------\n")
            prev_logfile_content = logfile_content
            match = regex.search(search_str, start_pos)

            if match:
                count = 0
                start_pos = match.end()
                target = match.group(1)
                size = int(match.group(2))
                url = match.group(3)
                type = match.group(4)
                direct = type == "Direct Install"
                filename = os.path.basename(urlsplit(url).path)
                filepath_relative = os.path.join(
                    self.chunk_download_dir_path_relative, target, filename)
                filepath = os.path.join(
                    self.fortnite_game_path, filepath_relative)

                q("log_replace", f"[{type}] Task found with URL:")
                q("log", url + "\n")

                if direct:
                    # This is not an update, but the first installation, we need more info to place the file correctly
                    if download_config is None:
                        regex_config_path = re.compile(
                            r"LogFortInstallBundleManager: Display: InstallBundleSourceBPS: " +
                            r"(?:Found and loaded download config file from|Loaded download config file from HTTP request - file:)" +
                            r".*?FortniteGame/(.*?Full.ini)$",
                            re.MULTILINE)
                        match = regex_config_path.search(logfile_content)
                        if match:
                            download_config_path = os.path.join(
                                self.fortnite_game_path, match.group(1))
                            try:
                                with open(download_config_path, "r", encoding="utf-8") as file:
                                    download_config = file.read()
                            except FileNotFoundError:
                                q("log", f"\n--------------\nERROR: The Fortnite download config file '{download_config_path}' was not found")
                                break
                            except Exception as e:
                                q("log", f"\n--------------\nUNEXPECTED ERROR while reading the Fortnite download config file: {e}")
                                break
                        else:
                            q("log", f"\n--------------\nERROR: Could not find download config file in the Fortnite log")
                            break

                    url_path = urlsplit(url).path[1:]
                    # We are looking for lines that look like this (no newlines inside):
                    # [2026.02.10-01.16.54:542][357]LogFortInstallBundleManager: Display: InstallBundleSourceBPS:
                    # Requesting Chunk Lang.zh-CN/7fbc73730c1adee57d0d497469668483985b803ff49685fb3f2db4f9f3a16164
                    # from CDN for Request Lang.zh-CN [1/1]: 50
                    # https://egdownload.fastly-edge.com/Fortnite/MobileContent/V2/7fbc73730c1adee57d0d
                    # 497469668483985b803ff49685fb3f2db4f9f3a16164 [Direct Install]
                    regex_download_config = re.compile(r',' + target + r'\].*?' +
                                                       r'DirectFile="' + url_path +
                                                       r',([^,]+),[^,]+,([^,]+),([^,\n]+)"\n',
                                                       re.DOTALL)
                    match = regex_download_config.search(download_config)
                    if match:
                        config_filename = match.group(1)
                        size = int(match.group(2))
                        filepath_relative = os.path.join(
                            self.chunk_download_dir_path_relative, target, config_filename)
                        filepath = os.path.join(
                            self.fortnite_game_path, filepath_relative)
                    else:
                        q("log_replace",
                          f"ERROR: Can't find the URL '{url_path}' in download config")
                        q("log", "Skipping the task")
                        continue

                if os.path.isfile(filepath) and os.path.getsize(filepath) == size:
                    q("log_replace",
                      f"File already found in correct location, skipping:\n{filepath_relative}\n\n")
                    continue

                try:
                    temp_file_path = os.path.join(
                        self.fortnite_game_path, '_tmp_download')
                    with open(temp_file_path, 'wb') as file:
                        with requests.get(url, stream=True) as response:
                            response.raise_for_status()

                            total = int(response.headers.get(
                                "content-length", 0))
                            start_time = time.time()
                            downloaded = 0

                            for chunk in response.iter_content(chunk_size=65536):
                                if cancel_event is not None and cancel_event.is_set():
                                    os.remove(temp_file_path)
                                    q("log_replace", "\nAborted")
                                    q("assistant_complete")
                                    return
                                if chunk:
                                    file.write(chunk)
                                    downloaded += len(chunk)
                                    elapsed = time.time() - start_time
                                    speed = ""
                                    if (elapsed > 0):
                                        speed = f" at {self.format_speed(downloaded/elapsed)}"
                                    if total > 0:
                                        percent = int(
                                            (downloaded / total) * 100)
                                        size_str = str(
                                            percent) + '% — ' + self.format_size(downloaded) + " of " + self.format_size(total)
                                    else:
                                        size_str = f"{downloaded / (1024 * 1024):.2f} MB"
                                    q("log_replace", "Downloading: " +
                                      size_str + speed)

                            elapsed = time.time() - start_time
                            speed = ""
                            if (elapsed > 0):
                                speed = f" at {self.format_speed(downloaded/elapsed)}"
                            size_str = self.format_size(downloaded)
                            q("log_replace", "Downloaded " + size_str + speed)

                        q("log", "Saving to: " + filepath_relative)
                        os.makedirs(os.path.dirname(filepath), exist_ok=True)
                        shutil.move(temp_file_path, filepath)
                except Exception as error:
                    q("log_replace", f"DOWNLOAD ERROR: {str(error)}")
                    q("log", "Skipping the task")

                q("log", "\n")
            else:
                if (count >= 120):
                    q("log_replace",
                      f"No tasks found for {count} seconds. Fortnite must have updated!")
                    q("log", "If it didn't, make sure to RESTART Fortnite before starting Update Assistant again.")
                    break
                else:
                    q("log_replace", f"No tasks found, waiting... {count}")
                    if cancel_event is not None:
                        cancel_event.wait(1)
                    else:
                        time.sleep(1)
        q("assistant_complete")

    def format_speed(self, bytes_per_sec):
        for unit in ["B/s", "KB/s", "MB/s", "GB/s", "TB/s"]:
            if bytes_per_sec < 1024:
                return f"{bytes_per_sec:.2f} {unit}"
            bytes_per_sec /= 1024
        return f"{bytes_per_sec:.2f} PB/s"

    def format_size(self, bytes):
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if bytes < 1024:
                return f"{bytes:.2f} {unit}"
            bytes /= 1024
        return f"{bytes:.2f} PB/s"

    def show(self):
        self.window.wait_window()
        return

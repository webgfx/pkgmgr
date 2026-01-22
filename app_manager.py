import customtkinter as ctk
import subprocess
import json
import threading
from tkinter import filedialog, messagebox
import os
import tempfile

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

class AppxManagerApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Windows Appx Manager")
        self.geometry("900x600")

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Top Bar (Search + Actions)
        self.top_frame = ctk.CTkFrame(self)
        self.top_frame.grid(row=0, column=0, padx=20, pady=(20, 10), sticky="ew")

        self.search_entry = ctk.CTkEntry(self.top_frame, placeholder_text="Search packages...")
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(10, 10), pady=10)
        self.search_entry.bind("<KeyRelease>", self.filter_packages)

        self.uninstall_selected_btn = ctk.CTkButton(self.top_frame, text="Uninstall Selected", command=self.confirm_uninstall_selected, width=120, fg_color="firebrick", hover_color="darkred")
        self.uninstall_selected_btn.pack(side="right", padx=(0, 10), pady=10)

        # List Area
        self.scrollable_frame = ctk.CTkScrollableFrame(self, label_text="Installed Packages")
        self.scrollable_frame.grid(row=1, column=0, padx=20, pady=(0, 20), sticky="nsew")
        self.scrollable_frame.grid_columnconfigure(0, weight=1)

        # Status Bar
        self.status_label = ctk.CTkLabel(self, text="Ready", anchor="w")
        self.status_label.grid(row=2, column=0, padx=20, pady=(0, 10), sticky="ew")

        self.all_packages = []
        self.package_widgets = []
        self.check_vars = {}
        self.search_job = None

        self.selected_item_frame = None
        self.last_frame_color = None
        self.dependency_map = {} # Maps dependency_name -> [list of dependent packages]

        # Load data
        self.load_packages_thread()

    def set_status(self, text):
        self.status_label.configure(text=text)

    def run_powershell(self, command):
        try:
            # -Command is implicit if passed as string but explicit is safer
            result = subprocess.run(["powershell", "-Command", command], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            return result.stdout, result.stderr
        except Exception as e:
            return None, str(e)

    def load_packages_thread(self):
        self.set_status("Loading packages...")
        threading.Thread(target=self._fetch_packages, daemon=True).start()

    def _fetch_packages(self):
        tmp_path = os.path.join(tempfile.gettempdir(), "appx_manager_pkgs.json")
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except:
                pass

        # Use Out-File to prevent buffer truncation and encoding issues
        cmd = f"Get-AppxPackage | Select-Object Name, Version, PackageFullName, Publisher, @{{Name='Dependencies'; Expression={{$_.Dependencies.Name}}}} | ConvertTo-Json -Depth 2 | Out-File -FilePath '{tmp_path}' -Encoding utf8"
        _, stderr = self.run_powershell(cmd)

        if not os.path.exists(tmp_path):
            self.after(0, self.show_error, f"Error fetching packages: {stderr}")
            self.after(0, self.cleanup_loading)
            return

        try:
            with open(tmp_path, 'r', encoding='utf-8-sig') as f:
                content = f.read().strip()

            if not content:
                data = []
            else:
                data = json.loads(content)
                if isinstance(data, dict): # Handle single result case
                    data = [data]

            # remove temp file
            try:
                os.remove(tmp_path)
            except:
                pass

            # Calculate which packages are dependencies for others
            # Maps dependency_name -> set of packages that depend on it
            dep_map = {}
            for pkg in data:
                pkg_name = pkg.get("Name", "Unknown")
                deps = pkg.get('Dependencies')
                if deps:
                    if isinstance(deps, str):
                        deps = [deps]
                    for d in deps:
                        if d not in dep_map:
                            dep_map[d] = set()
                        dep_map[d].add(pkg_name)

            self.dependency_map = dep_map
            self.all_packages = data
            self.after(0, self.update_package_list)
        except json.JSONDecodeError as e:
            self.after(0, self.show_error, f"Failed to parse package data: {e}")
            self.after(0, lambda: self.set_status("Error loading packages."))
        except Exception as e:
            self.after(0, self.show_error, f"An unexpected error occurred: {e}")
            self.after(0, lambda: self.set_status("Error loading packages."))

    def cleanup_loading(self):
        # Deprecated
        pass

    def highlight_package(self, frame):
        if self.selected_item_frame == frame:
            return

        # Reset previous
        if self.selected_item_frame and self.selected_item_frame.winfo_exists():
            # If we don't have the original color saved, we might have an issue.
            # However, since all frames are created same, we can grab it from new frame before changing?
            # Or better, just rely on customtkinter theme default which is usually what it was initialized with unless specified.
            # But wait, we can just save it.
            if self.last_frame_color is not None:
                self.selected_item_frame.configure(fg_color=self.last_frame_color)

        self.selected_item_frame = frame

        # Save current color (which is default)
        # Note: cget returns the color value
        self.last_frame_color = frame.cget("fg_color")

        # Set highlight
        self.selected_item_frame.configure(fg_color=("gray75", "gray35"))

    def update_package_list(self, filter_text=""):
        # Clear existing
        for widget in self.package_widgets:
            widget.destroy()
        self.package_widgets.clear()
        self.check_vars.clear()
        self.selected_item_frame = None

        filter_text = filter_text.lower()

        # Prepare list to render
        self._render_queue = []

        for pkg in self.all_packages:
            name = pkg.get("Name", "Unknown")
            full_name = pkg.get("PackageFullName", "")

            if filter_text and (filter_text not in name.lower() and filter_text not in full_name.lower()):
                continue
            self._render_queue.append(pkg)

        self.set_status(f"Rendering {len(self._render_queue)} packages...")
        self.after(0, lambda: self._process_render_batch(0))

    def _process_render_batch(self, start_idx):
        batch_size = 20
        end_idx = min(start_idx + batch_size, len(self._render_queue))

        for i in range(start_idx, end_idx):
            pkg = self._render_queue[i]
            self._create_package_widget(pkg, i)

        if end_idx < len(self._render_queue):
            # Schedule next batch
            self.after(10, lambda: self._process_render_batch(end_idx))
        else:
            # Finished
            self.set_status(f"Loaded {len(self.all_packages)} packages.")
            self._render_queue = [] # Clear memory

    def _create_package_widget(self, pkg, index):
            name = pkg.get("Name", "Unknown")
            full_name = pkg.get("PackageFullName", "")

            # Item Frame
            item_frame = ctk.CTkFrame(self.scrollable_frame)
            item_frame.grid(row=index, column=0, padx=5, pady=5, sticky="ew")
            item_frame.grid_columnconfigure(1, weight=1)

            # Bind click events
            item_frame.bind("<Button-1>", lambda e, f=item_frame: self.highlight_package(f))

            # Checkbox
            var = ctk.BooleanVar()
            chk = ctk.CTkCheckBox(item_frame, text="", variable=var, width=24)
            chk.grid(row=0, column=0, padx=(10, 5), pady=5, sticky="w")
            self.check_vars[full_name] = var

            # Labels
            info_text = f"{name}\nVersion: {pkg.get('Version', 'N/A')}"

            dependents = self.dependency_map.get(name)
            is_dep = bool(dependents)

            deps = pkg.get('Dependencies')
            if deps:
                if isinstance(deps, str):
                    deps = [deps]
                if deps: # check again in case it was empty list
                    info_text += f"\nDependencies: {', '.join(deps)}"

            if is_dep:
                # Convert set to sorted list for display
                dep_list = sorted(list(dependents))
                # Limit list if too long
                if len(dep_list) > 3:
                    dep_str = ", ".join(dep_list[:3]) + f", and {len(dep_list)-3} more"
                else:
                    dep_str = ", ".join(dep_list)
                info_text += f"\n(Dependency for: {dep_str})"
            
            label = ctk.CTkLabel(item_frame, text=info_text, anchor="w", justify="left")

            if is_dep:
                # Tuple (light_mode, dark_mode) for better contrast
                label.configure(text_color=("#2980B9", "#5DADE2"))
            elif deps:
                # Tuple (light_mode, dark_mode) for better contrast
                label.configure(text_color=("#BA4A00", "#F39C12"))

            label.grid(row=0, column=1, padx=5, pady=5, sticky="w")

            # Bind click for label too so clicking text works
            label.bind("<Button-1>", lambda e, f=item_frame: self.highlight_package(f))

            self.package_widgets.append(item_frame)

    def filter_packages(self, event=None):
        if self.search_job:
            self.after_cancel(self.search_job)
        self.search_job = self.after(300, self._perform_search)

    def _perform_search(self):
        search_text = self.search_entry.get()
        self.update_package_list(search_text)

    def confirm_uninstall_selected(self):
        selected_packages = [name for name, var in self.check_vars.items() if var.get()]

        if not selected_packages:
            messagebox.showinfo("No Selection", "Please select packages to uninstall.")
            return

        if messagebox.askyesno("Confirm Bulk Uninstall", f"Are you sure you want to uninstall {len(selected_packages)} packages?"):
            self.set_status(f"Uninstalling {len(selected_packages)} packages...")
            threading.Thread(target=self._uninstall_selected_packages, args=(selected_packages,), daemon=True).start()

    def _uninstall_selected_packages(self, packages):
        count = len(packages)
        errors = []

        for i, full_name in enumerate(packages):
            self.after(0, lambda idx=i: self.set_status(f"Uninstalling {idx+1}/{count}: {full_name}..."))

            cmd = f"Remove-AppxPackage -Package '{full_name}'"
            stdout, stderr = self.run_powershell(cmd)

            if stderr:
                errors.append(f"{full_name}: {stderr}")

        if errors:
            error_msg = "\n".join(errors[:5])
            if len(errors) > 5:
                error_msg += f"\n...and {len(errors)-5} more."
            self.after(0, lambda: self.show_error(f"Some uninstallations failed:\n{error_msg}"))
            self.after(0, lambda: self.set_status(f"Finished with {len(errors)} errors."))
        else:
             self.after(0, lambda: self.set_status(f"Successfully uninstalled {count} packages."))

        # Refresh list
        self.after(0, self.load_packages_thread)

    def confirm_uninstall(self, package_full_name):
        # CustomTkinter doesn't have a message box, using standard tkinter message box
        from tkinter import messagebox
        if messagebox.askyesno("Confirm Uninstall", f"Are you sure you want to uninstall:\n{package_full_name}?"):
            self.set_status(f"Uninstalling {package_full_name}...")
            threading.Thread(target=self._uninstall_package, args=(package_full_name,), daemon=True).start()

    def _uninstall_package(self, package_full_name):
        cmd = f"Remove-AppxPackage -Package '{package_full_name}'"
        stdout, stderr = self.run_powershell(cmd)

        if stderr:
             self.after(0, lambda: self.show_error(f"Failed to uninstall: {stderr}"))
             self.after(0, lambda: self.set_status(f"Error uninstalling {package_full_name}"))
        else:
             self.after(0, lambda: self.set_status(f"Successfully uninstalled {package_full_name}"))
             # Refresh list
             self.after(0, self.load_packages_thread)

    def install_package_dialog(self):
        file_path = filedialog.askopenfilename(
            title="Select App Package",
            filetypes=[("App Packages", "*.appx *.msix *.appxbundle *.msixbundle"), ("All Files", "*.*")]
        )
        if file_path:
            self.set_status(f"Installing {os.path.basename(file_path)}...")
            threading.Thread(target=self._install_package, args=(file_path,), daemon=True).start()

    def _install_package(self, file_path):
        # Convert path to raw string for powershell
        cmd = f"Add-AppxPackage -Path '{file_path}'"
        stdout, stderr = self.run_powershell(cmd)

        if stderr:
            self.after(0, lambda: self.show_error(f"Failed to install: {stderr}"))
            self.after(0, lambda: self.set_status(f"Error installing package."))
        else:
            self.after(0, lambda: self.set_status(f"Successfully installed package."))
            self.after(0, self.load_packages_thread)

    def show_error(self, message):
        from tkinter import messagebox
        messagebox.showerror("Error", message)

if __name__ == "__main__":
    app = AppxManagerApp()
    app.mainloop()

"""
Verify II-Agent setup and core components
"""
import sys
import os
import importlib.util

def verify_file_exists(file_path):
    """Verify a file exists."""
    if os.path.exists(file_path):
        print(f"✅ {file_path}: Found")
        return True
    else:
        print(f"❌ {file_path}: Missing")
        return False

def verify_python_module(module_path, file_path):
    """Verify a Python module can be imported."""
    try:
        spec = importlib.util.spec_from_file_location(module_path, file_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        print(f"✅ {module_path}: Importable")
        return True
    except Exception as e:
        print(f"❌ {module_path}: Import error - {e}")
        return False

def main():
    print("🔍 Verifying II-Agent Setup...")
    print("=" * 50)
    
    # Check core files
    core_files = [
        "src/ii_agent/__init__.py",
        "src/ii_agent/core/__init__.py", 
        "src/ii_agent/core/agent.py",
        "src/ii_agent/tools/__init__.py",
        "src/ii_agent/tools/base_tool.py",
        "src/ii_agent/llm/__init__.py",
        "src/ii_agent/llm/base_client.py",
        "src/ii_agent/utils/__init__.py",
        "src/ii_agent/utils/logging_config.py"
    ]
    
    file_checks = []
    for file_path in core_files:
        file_checks.append(verify_file_exists(file_path))
    
    # Check Python imports
    import_checks = []
    if all(file_checks):
        python_modules = [
            ("ii_agent.core.agent", "src/ii_agent/core/agent.py"),
            ("ii_agent.tools.base_tool", "src/ii_agent/tools/base_tool.py"),
            ("ii_agent.llm.base_client", "src/ii_agent/llm/base_client.py"),
            ("ii_agent.utils.logging_config", "src/ii_agent/utils/logging_config.py")
        ]
        
        for module_name, file_path in python_modules:
            import_checks.append(verify_python_module(module_name, file_path))
    
    print("=" * 50)
    if all(file_checks) and all(import_checks):
        print("🎉 All II-Agent core components verified successfully!")
        print("✅ Ready to integrate with your TCS BaNCS tools")
    else:
        print("⚠️ Some components are missing or have errors")
        print("📝 Please create the missing files using the provided code")
    
    return all(file_checks) and all(import_checks)

if __name__ == "__main__":
    main()
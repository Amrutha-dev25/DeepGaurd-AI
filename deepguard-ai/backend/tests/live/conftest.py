# Nothing in this folder runs with the normal suite: everything here calls real
# services or a running server. The scripts in manual/ also open fixed D:/ paths
# when imported, which breaks collection on any other machine.
collect_ignore_glob = ["manual/*.py", "eval/*.py"]

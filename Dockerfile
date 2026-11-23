# Image Docker pour le controleur Ryu.
# Ryu ne s'installe pas sur les Python recents : on fige Python 3.9
# et les versions de setuptools et eventlet.
FROM python:3.9
RUN pip install --no-cache-dir "setuptools==57.5.0" wheel pbr \
 && pip install --no-cache-dir --no-build-isolation eventlet==0.30.2 ryu==4.34
WORKDIR /app
EXPOSE 6653
CMD ["ryu-manager", "ryu.app.simple_switch_13"]
